import torch
import torch.nn as nn
from torch.nn import functional as F

# hyperparameters
batch_size = 64 # how many independent sequences will we process in parallel?
block_size = 256 # what is the maximum context length for predictions?
max_iters = 5000
eval_interval = 500
learning_rate = 3e-4
device = 'cuda' if torch.cuda.is_available() else 'cpu'
eval_iters = 200
n_embed = 384
n_head = 6
n_layer = 6
dropout = 0.2  # 训练时每个 Dropout 层随机丢弃的比例；model.eval() 时自动关闭
# cpu 跑不完，
# loss能降低到1.48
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

        # attention 权重上的 dropout：随机切断一部分"我该看谁"的连边
        # 逼模型不要依赖单一路径，相当于对路由做集成
        self.dropout = nn.Dropout(dropout)

        #  mask登记成 buffer：下三角图案永远不变，一次算好，不必每步 torch.tril(torch.ones(...))
        # 形状 (block_size, block_size) = (256, 256)
        self.register_buffer('tril', torch.tril(torch.ones(block_size, block_size)))

    def forward(self, x):
        B, T, C = x.shape
        k = self.key(x)
        q = self.query(x)
        # 除以 sqrt(head_size) 而不是 sqrt(C)：缩放对象是点积的维度
        # q:(B,T,64) @ k^T:(B,64,T) -> wei:(B,T,T) = (64,256,256)
        wei = q @ k.transpose(-2, -1) * self.head_size**-0.5  # (B, T, head_size) @ (B, head_size, T) ---> (B, T, T) 
        # 因果 mask：只允许看 j<=i。必须切片 [:T,:T]，生成时 T 可能小于 block_size
        wei = wei.masked_fill(self.tril[:T, :T] == 0, float('-inf'))  # （B, T, T)
        wei = F.softmax(wei, dim=-1)
        wei = self.dropout(wei)  # (B,T,T) 丢掉一部分权重；剩余权重不再和为 1，但训练时无所谓
        v = self.value(x)
        out = wei @ v
        return out


class MultiHeadAttention(nn.Module):
    """ multiple heads of self-attention in parallel """

    def __init__(self, num_heads, head_size):
        super().__init__()
        self.heads = nn.ModuleList([Head(head_size) for _ in range(num_heads)])
        # W_O：把各头拼起来的结果重新混合一遍
        # 这就是多头真正的价值所在——没有它，6 个头住在互不相交的 64 维子空间里
        # proj: (384, 384) = (head_size*n_head, head_size*n_head)
        self.proj = nn.Linear(head_size * num_heads, n_embed)
        # 输出投影后的 dropout（残差分支上的 dropout）
        self.dropout = nn.Dropout(dropout)

    def forward(self, x):
        # 单头 out: (B, T, head_size) = (64, 256, 64)
        # 多头 cat out: (B, T, h * head_size) = (64, 256, 384) = (B, T, n_embed)
        out = torch.cat([h(x) for h in self.heads], dim=-1)
        out = self.dropout(self.proj(out))
        return out


class FeedFoward(nn.Module):
    """ a simple linear layer followed by a non-linearity"""\

    # MultiHeadAttention： 沿着 T 维混合：token间交换信息
    # FeedForward: 沿着 C 维混合：每个token对自己的 384 维做推理（不跨位置、不跨 batch）
    # 加权平均是softmax算出来的，每行非负且和为1 ( 这在数学上叫凸组合。)
    # 加权平均天生表达不了 AND。它只能表达"A 占 30%，B 占 50%，C 占 20%"这种折中
    # 设 v₁ 是"我是名词"，v₂ 是"我是复数"。平均一下得到的是"半个名词半个复数"的模糊向量，而不是"复数名词"这个新的、更具
    # 体的概念。新概念必须有非线性才能生成。
    #  有工作（Geva et al. 2021）把 FFN 解释成键值记忆库：
    #  - W₁ 的每一行是一个 key（"检测某种模式是否存在"）
    #  - W₂ 的每一列是对应的 value（"如果存在，就输出这个知识"）
    #  - ReLU 负责稀疏化：大部分 key 不匹配 → 输出 0 → 只有少数神经元激活

    def __init__(self, n_embd):
        super().__init__()
        # 4 倍宽度是标配：条数(4C) = 记忆库能装多少条 key，维度(C) = 每条 value 的容量
        # 这里 C = 384，所以 4C = 1536
        self.net = nn.Sequential(
            nn.Linear(n_embd, 4 * n_embd),  # W₁:(1536,384) 键/探测器   (64,256,384)   -> (64,256,1536)
            nn.ReLU(),                       # 寻址：稀疏门，只有命中的少数神经元开火
            nn.Linear(4 * n_embd, n_embd),  # W₂:(384,1536) 值/内容     (64,256,1536) -> (64,256,384)
            nn.Dropout(dropout),             # 随机失活：随机丢弃部分记忆条目，防止死记硬背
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
        # Pre-norm：LayerNorm 只挂在【分支】上，根不动传送带主路
        # 每个子层一个 LN（两份独立参数，不能共用）
        # LayerNorm 的作用是把每个 token 的表示幅度拉回 1，防止残差累积导致数值过大 ———— 跨【特征 C】归一化
        # BatchNorm 是沿着 batch 维度归一化 ---- 跨【样本 B】归一化（保留特征轴），适合卷积网络
        # BatchNorm 问的是「这个特征在整个 batch 里排第几」；
        # LayerNorm 问的是「这个样本内部的各项之间相对关系如何」。
        # 
        # BN:
        # x = [[0.1,100], 
        # #    [0.3, 300]]
        # batch_size = 2
        # 归一化按列每个神经元(feature)归一化
        # 神经元1: [0.1, 0.3]
        # 神经元2: [100, 300]
        # 归一化后：
        # 神经元1: [0.1, 0.3] -> 归一化后: [-1, 1]
        # 神经元2: [100, 300] -> 归一化后: [-1, 1]
        # 消除了不同神经元幅度差异带来的影响
        # 
        # LN:
        # x = [[0.1,100], 
        #      [0.3, 300]]
        # 归一化按行每个样本归一化
        # 样本1: [0.1, 100]
        # 样本2: [0.3, 300]
        # 归一化后：
        # 样本1: [0.1, 100] -> 归一化后: [-1, 1]
        # 样本2: [0.3, 300] -> 归一化后: [-1, 1]
        # 消除了同一样本内部特征幅度差异带来的影响
        # 
        # 对 Transformer:
        # 你要的是：  每个 token 向量归一化（保留 token 内部的形状）
        #           不许受别的句子影响
        # 所以用 LayerNorm 按 token 内部归一化，而不是按 batch 归一化
        self.ln1 = nn.LayerNorm(n_embd)
        self.ln2 = nn.LayerNorm(n_embd)

    def forward(self, x):
        # 残差连接：x 是一条"传送带"，每个子层只往上写增量 Δx，而不是覆盖它
        # 好处一：梯度有一条恒等高速公路直通底层，深层也能训 （梯度不会归零）
        # 好处二：子层只需学"改什么"，不必重建整个表示，前面的表示可以直接沿着残差传下去
        # 残差把梯度传播从「乘法」变成「加法」，因此消除了指数衰减/爆炸这个病根；但保证的是"量级可控"，不是"永远不小"
        # 无残差的梯度是纯连乘（一层不完美就层层放大/衰减）；有残差的梯度里永远夹着一个 I，它不参与连乘
        #
        # Pre-norm 的顺序：x = x + F(LN(x))
        #   归一化放在【分支】上 → 主路上的 I 是裸的 → 梯度高速公路上没有收费站
        #   对比 Post-norm：x = LN(x + F(x))，恒等路径被 LN 的导数污染，深了还要 warmup
        #   LN 只归一化"读出来的副本"，不改传送带本身 → 信息仍然无损保留
        #
        # 为什么非加不可：残差让 ‖x‖ 随层数累积（1 → 1.3 → 1.6 → …）
        # 幅度过大 → 下一层的点积/softmax 饱和 → 梯度反而变小。LN 把每次读到的幅度拉回 1
        x = x + self.sa(self.ln1(x))    # 通信：沿 T 维混合
        x = x + self.ffwd(self.ln2(x))  # 计算：沿 C 维混合
        return x


# super simple bigram model
class BigramLanguageModel(nn.Module):

    def __init__(self, vocab_size):
        super().__init__()
        # each token directly reads off the logits for the next token from a lookup table

        # shape: (65, 384) = (vocab_size, n_embed)
        # 查表用 token id (B, T) = (64, 256)
        # 字符 -> 384维身份向量
        self.token_embedding_table = nn.Embedding(vocab_size, n_embed)    

        # shape: (256, 384) = (block_size, n_embed)
        # 位置 arange(T) = 0 .. T-1
        # 第t个位置 -> 384维位置向量
        # 也是可训练的参数，有点像bias
        self.position_embedding_table = nn.Embedding(block_size, n_embed)

        # 每个block
        # 6 heads of self-attention followed by feed-forward network
        # n_embed = head_size * n_head → 384 = 64 * 6
        # single head shape: (B, T, head_size) = (64, 256, 64)
        # multi-head shape: (B, T, n_embed)   = (64, 256, 384)
        self.blocks = nn.Sequential(*[Block(n_embed, n_head=n_head) for _ in range(n_layer)])

        # 末端 LN：整条传送带从头到尾没人约束幅度，读之前必须归一化一次
        # （这是 pre-norm 的必备收尾，post-norm 不需要）
        self.ln_f = nn.LayerNorm(n_embed)

        self.lm_head = nn.Linear(n_embed, vocab_size)

    def forward(self, idx, targets=None):

        # 数据流
        # idx (B,T) int64
        #  ├─ token_embedding_table  → (B,T,384)   "我是谁"
        #  ├─ position_embedding_table → (T,384)   "我在哪"      ┐ 相加
        #  →  x (B,T,384)                                       ┘
        #  →  blocks ×6 → (B,T,384)      ← 每个 block: x+通信 → x+计算（残差串联）
        #  →  ln_f(x)   → (B,T,384)      ← 末端归一化，把传送带幅度拉回 1
        #  →  lm_head(x)  → (B,T,65)     ← 每位置出 65 个 logits
        #  →  cross_entropy(logits.view(-1,65), targets.view(-1))

        B, T = idx.shape

        # idx and targets are both (B,T) tensor of integers
        tok_emb = self.token_embedding_table(idx) # (B,T,C)  (64, 256, 384)
        pos_emb = self.position_embedding_table(torch.arange(T, device=idx.device)) # (T,C) (256, 384)
        x = tok_emb + pos_emb # (B,T,C) (64, 256, 384)
        x = self.blocks(x) # 6 个 block，带残差 → (B,T,C) (64, 256, 384)
        x = self.ln_f(x) # 末端归一化 → (B,T,C)
        logits = self.lm_head(x) # (64, 256, 65)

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

