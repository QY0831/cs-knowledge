import torch
import torch.nn as nn
import math

class MultiHeadAttention(nn.Module):
    def __init__(self, d_model, num_heads):
        super().__init__()
        assert d_model % num_heads == 0, "d_model 必须能被 num_heads 整除"

        self.d_model = d_model
        self.num_heads = num_heads
        self.d_k = d_model // num_heads
        # 多头 !=  把 Self-Attention 重复算好几遍，输入输出维度不变
        # 而是切分成多个头，每个头独立计算注意力，然后再拼接起来
        # 8 维向量被切成 2 份，每份 4 维
        # 2 组注意力并行计算，互不干扰
        # 2 个 4 维结果拼接回 8 维

        self.W_q = nn.Linear(d_model, d_model)
        self.W_k = nn.Linear(d_model, d_model)
        self.W_v = nn.Linear(d_model, d_model)
        self.W_o = nn.Linear(d_model, d_model) # 输出线性变换，用于将多头注意力的拼接结果映射回 d_model 维度

    def forward(self, x):
        batch_size, seq_len, _ = x.shape

        Q = self.W_q(x) # (1, 3, 8)
        K = self.W_k(x)
        V = self.W_v(x)

        # 切分成多头: (batch, seq_len, d_model) -> (batch, num_heads, seq_len, d_k)
        # (1, 3, 8) -> (1, 3, 2, 4) -> (1, 2, 3, 4)
        Q = Q.view(batch_size, seq_len, self.num_heads, self.d_k).transpose(1, 2) # (1, 2, 3, 4)
        K = K.view(batch_size, seq_len, self.num_heads, self.d_k).transpose(1, 2)
        V = V.view(batch_size, seq_len, self.num_heads, self.d_k).transpose(1, 2)

        # 缩放点积注意力（和 EP05 完全一样的公式，只是多了 num_heads 这一维）
        # Q: (batch, num_heads, seq_len, d_k)
        # K: (batch, num_heads, seq_len, d_k)
        # K.transpose(-2, -1): (batch, num_heads, d_k, seq_len)
        # scores: (batch, num_heads, seq_len, seq_len)
        scores = torch.matmul(Q, K.transpose(-2, -1)) / math.sqrt(self.d_k)
        attn_weights = torch.softmax(scores, dim=-1)
        attn_output = torch.matmul(attn_weights, V)

        # 拼接多头: (batch, num_heads, seq_len, d_k) -> (batch, seq_len, d_model)
        # contiguous() 是因为 transpose 之后张量在内存里不再连续存储，直接 view 会报错，需要先重新整理内存布局。
        attn_output = attn_output.transpose(1, 2).contiguous().view(
            batch_size, seq_len, self.d_model
        )

        output = self.W_o(attn_output)
        return output, attn_weights


vocab = {"猫": 0, "吃": 1, "鱼": 2}
d_model = 8
num_heads = 2

torch.manual_seed(42)
embedding = nn.Embedding(len(vocab), d_model)

sentence = ["猫", "吃", "鱼"]
token_ids = torch.tensor([[vocab[w] for w in sentence]])
x = embedding(token_ids)  # (1, 3, 8)

mha = MultiHeadAttention(d_model=d_model, num_heads=num_heads)
output, attn_weights = mha(x)

print("输入 shape:", x.shape)              # torch.Size([1, 3, 8])
print("输出 shape:", output.shape)          # torch.Size([1, 3, 8])
print("注意力权重 shape:", attn_weights.shape)  # torch.Size([1, 2, 3, 3])
# 1: batch size
# 2: num heads
# 3, 3: seq_len x seq_len 的注意力矩阵，三个字对三个字