import torch
import torch.nn as nn
from torch.nn import functional as F

# hyperparameters
batch_size = 32 # how many independent sequences will we process in parallel?
block_size = 8 # what is the maximum context length for predictions?
max_iters = 5000
eval_interval = 300
learning_rate = 1e-3
device = 'cuda' if torch.cuda.is_available() else 'cpu'
eval_iters = 200
n_embed = 32
# ------------

torch.manual_seed(1337)

# wget https://raw.githubusercontent.com/karpathy/char-rnn/master/data/tinyshakespeare/input.txt
with open('input.txt', 'r', encoding='utf-8') as f:
    text = f.read()

# here are all the unique characters that occur in this text
chars = sorted(list(set(text)))
vocab_size = len(chars)
# create a mapping from characters to integers
stoi = { ch:i for i,ch in enumerate(chars) }
itos = { i:ch for i,ch in enumerate(chars) }
encode = lambda s: [stoi[c] for c in s] # encoder: take a string, output a list of integers
decode = lambda l: ''.join([itos[i] for i in l]) # decoder: take a list of integers, output a string

# Train and test splits
data = torch.tensor(encode(text), dtype=torch.long)
n = int(0.9*len(data)) # first 90% will be train, rest val
train_data = data[:n]
val_data = data[n:]

# data loading
def get_batch(split):
    # generate a small batch of data of inputs x and targets y
    data = train_data if split == 'train' else val_data
    ix = torch.randint(len(data) - block_size, (batch_size,))
    x = torch.stack([data[i:i+block_size] for i in ix])
    y = torch.stack([data[i+1:i+block_size+1] for i in ix])
    x, y = x.to(device), y.to(device)
    return x, y

@torch.no_grad()
def estimate_loss():
    out = {}
    model.eval()
    for split in ['train', 'val']:
        losses = torch.zeros(eval_iters)
        for k in range(eval_iters):
            X, Y = get_batch(split)
            logits, loss = model(X, Y)
            losses[k] = loss.item()
        out[split] = losses.mean()
    model.train()
    return out


class Head(nn.Module):

    def __init__(self, head_size):
        super().__init__()
        self.head_size = head_size
        self.key = nn.Linear(n_embed, head_size, bias=False)
        self.query = nn.Linear(n_embed, head_size, bias=False)
        self.value = nn.Linear(n_embed, head_size, bias=False)

        #  mask登记成 buffer：下三角图案永远不变，一次算好，不必每步 torch.tril(torch.ones(...))
        self.register_buffer('tril', torch.tril(torch.ones(block_size, block_size)))

    def forward(self, x):
        B, T, C = x.shape
        k = self.key(x)
        q = self.query(x)
        # 除以 sqrt(head_size) 而不是 sqrt(C)：缩放对象是点积的维度
        wei = q @ k.transpose(-2, -1) * self.head_size**-0.5  # (B, T, C) @ (B, C, T) ---> (B, T, T) 
        # 因果 mask：只允许看 j<=i。必须切片 [:T,:T]，生成时 T 可能小于 block_size
        wei = wei.masked_fill(self.tril[:T, :T] == 0, float('-inf'))  # （B, T, T)
        wei = F.softmax(wei, dim=-1)
        v = self.value(x)
        out = wei @ v
        return out


class MultiHeadAttention(nn.Module):
    """ multiple heads of self-attention in parallel """

    def __init__(self, num_heads, head_size):
        super().__init__()
        self.heads = nn.ModuleList([Head(head_size) for _ in range(num_heads)])

    def forward(self, x):
        # 单头 out: (B, T, head_size)
        # 多头 out: (B, T, h * head_size)
        return torch.cat([h(x) for h in self.heads], dim=-1)


class FeedFoward(nn.Module):
    """ a simple linear layer followed by a non-linearity"""\

    # MultiHeadAttention： 沿着 T 维混合：token间交换信息
    # FeedForward: 沿着 C 维混合：每个token对自己的32维做推理
    # 加权平均是softmax算出来的，每行非负且和为1 ( 这在数学上叫凸组合 convex combination。)
    # 加权平均天生表达不了 AND。它只能表达"A 占 30%，B 占 50%，C 占 20%"这种折中
    # 注意力层输出的本质是各个token的 v 按不同比例混合
    # 设 v₁ 是"我是名词"，v₂ 是"我是复数"。平均一下得到的是"半个名词半个复数"的模糊向量，而不是"复数名词"这个新的、更具
    # 体的概念。新概念必须有非线性才能生成。
    #  有工作（Geva et al. 2021）把 FFN 解释成键值记忆库：
    #  - W₁ 的每一行是一个 key（"检测某种模式是否存在"）
    #  - W₂ 的每一列是对应的 value（"如果存在，就输出这个知识"）
    #  - ReLU 负责稀疏化：大部分 key 不匹配 → 输出 0 → 只有少数神经元激活

    def __init__(self, n_embd):
        super().__init__()
        self.net = nn.Sequential( 
            nn.Linear(n_embd, 4 * n_embd),  # (B,T,32) @ (32,128)^T -> (B,T,128)
            nn.ReLU(),
            nn.Linear(4 * n_embd, n_embd),   # W_2: 值/内容 
        )

    def forward(self, x):
        return self.net(x)


class Block(nn.Module):
    """ Transformer block: communicaiton followed by computation"""

    def __init__(self, n_embd, n_head):
        super().__init__()
        head_size = n_embd // n_head
        self.sa = MultiHeadAttention(n_head, head_size)
        self.ffwd = FeedFoward(n_embd)

    def forward(self, x):
        x = self.sa(x)
        x = self.ffwd(x)
        return x


# super simple bigram model
class BigramLanguageModel(nn.Module):

    def __init__(self, vocab_size):
        super().__init__()
        # each token directly reads off the logits for the next token from a lookup table

        # weight shape: (65,32)
        # 查表用 token id (B, T)
        # 字符 -> 32维身份向量
        self.token_embedding_table = nn.Embedding(vocab_size, n_embed)    

        # weight shape: (8, 32)
        # 位置 arange(T) = 0 .. T-1
        # 第t个位置 -> 32维位置向量
        # 也是可训练的参数，有点像bias
        self.position_embedding_table = nn.Embedding(block_size, n_embed)

        self.sa_head = MultiHeadAttention(4, n_embed // 4) # 4 heads of 8-dimentional self-attention
        self.ffwd = FeedFoward(n_embed)
        self.lm_head = nn.Linear(n_embed, vocab_size) # 输出头

        # dataflow
        # idx:          (B,T) = (32, 8) 32个样本，每个样本8个token
        #  - tok_emb:   (B,T,n_embed) = (32, 8, 32)  每个token对应32维向量
        #                weight shape (vocab_size, n_embed) = (65, 32)
        #  - pos_emb:   (T,n_embed) = (8, 32)        每个位置对应32维向量
        #                weight shape (block_size, n_embed) = (8, 32)
        # 
        # 计算 x = tok_emb + pos_emb          (32,8,32)+(8,32) → (32,8,32)
        # 
        #  - sa_head： 4个head, 每个head 8维，输出 (B,T,n_embed) = (32,8,32)
        #       参数 每个head: W_k: (n_embd, head_size) = (32, 8)
        #                     W_q: (n_embd, head_size) = (32, 8)
        #                     W_v: (n_embd, head_size) = (32, 8)
        #       k = x @ W_k.T            (32,8,32)@(32,8) → (32,8,8) “我能提供什么”
        #       q = x @ W_q.T            (32,8,32)@(32,8) → (32,8,8) “我要找什么”
        #       v = x @ W_v.T            (32,8,32)@(32,8) → (32,8,8) "如果你对我感兴趣，这是我能传达给你的信息"
        #       wei = q @ k.transpose(-2, -1) * head_size**-0.5  (32,8,8) @ (32,8,8).T → (32,8,8) 
        #           再经过masked_fill和softmax，得到每个q和k之间的注意力
        #       out = wei @ v            (32,8,8) @ (32,8,8) → (32,8,8)
        #  - 多头拼接后得到 (B,T,n_embed) = (32,8,32)
        #
        #  - ffwd: 经过前馈网络，保持 (B,T,n_embed) = (32,8,32)
        #        W_1 : (C,C) = (32,32)  +  b_1 : (C,) = (32,)
        #        h = relu(x @ W_1.T + b_1)   (32,8,32)@(32,32) → (32,8,32)
        #       
        #  - lm_head: 线性层输出 (B,T,vocab_size) = (32,8,65)
        #        W_lm : (V,C) = (65,32)  +  b_lm : (V,) = (65,)
        #        logits = h @ W_lm.T + b_lm  (32,8,32)@(32,65) → (32,8,65)
        # 
        #  预测每个位置的下一个 token
        #  logits.view(256, 65)                256 = 32×8 个独立预测
        #  loss = cross_entropy(logits.view(B*T,V), targets.view(B*T))
        #  


    def forward(self, idx, targets=None):

        # 数据流
        # idx (B,T) int64
        #  ├─ token_embedding_table  → (B,T,32)   "我是谁"
        #  ├─ position_embedding_table → (T,32)   "我在哪"      ┐ 相加
        #  →  x (B,T,32)                                       ┘
        #  →  sa_head(x)  → (B,T,32)     ← 通信：token 之间交换信息
        #  →  lm_head(x)  → (B,T,65)     ← 每位置出 65 个 logits
        #  →  cross_entropy(logits.view(-1,65), targets.view(-1))

        B, T = idx.shape

        # idx and targets are both (B,T) tensor of integers
        tok_emb = self.token_embedding_table(idx) # (B,T,C)  (4, 6, 32)
        pos_emb = self.position_embedding_table(torch.arange(T)) # (T,C) (6, 32)
        x = tok_emb + pos_emb # (B,T,C) (4, 6, 32)
        x = self.sa_head(x) # (B,T,C) (4, 6, 32)
        x = self.ffwd(x) # (B,T,C) (4, 6, 32)
        logits = self.lm_head(x) # (4, 6, 65)

        if targets is None:
            loss = None
        else:
            B, T, C = logits.shape
            logits = logits.view(B*T, C)
            targets = targets.view(B*T)
            loss = F.cross_entropy(logits, targets)

        return logits, loss

    def generate(self, idx, max_new_tokens):
        # idx is (B, T) array of indices in the current context
        for _ in range(max_new_tokens):
            # crop idx to the last block_size tokens（位置表只有 block_size 行）
            idx_cond = idx[:, -block_size:]
            # get the predictions
            logits, _ = self(idx_cond)          # 生成时不给 targets，loss 无用
            # focus only on the last time step
            logits = logits[:, -1, :] # becomes (B, C)
            # apply softmax to get probabilities
            probs = F.softmax(logits, dim=-1) # (B, C)
            # sample from the distribution
            idx_next = torch.multinomial(probs, num_samples=1) # (B, 1)
            # append sampled index to the running sequence
            idx = torch.cat((idx, idx_next), dim=1) # (B, T+1)
        return idx

model = BigramLanguageModel(vocab_size)
m = model.to(device)

# create a PyTorch optimizer
optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)

for iter in range(max_iters):

    # every once in a while evaluate the loss on train and val sets
    if iter % eval_interval == 0:
        losses = estimate_loss()
        print(f"step {iter}: train loss {losses['train']:.4f}, val loss {losses['val']:.4f}")

    # sample a batch of data
    xb, yb = get_batch('train')

    # evaluate the loss
    logits, loss = model(xb, yb)
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    optimizer.step()

# generate from the model
context = torch.zeros((1, 1), dtype=torch.long, device=device)
print(decode(m.generate(context, max_new_tokens=500)[0].tolist()))

