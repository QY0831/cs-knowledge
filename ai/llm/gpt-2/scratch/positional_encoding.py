import torch
import math

vocab = {"猫": 0, "吃": 1, "鱼": 2}
d_model = 8
max_len = 10  # 预先算好足够长度的位置编码，用多少截多少

def get_positional_encoding(max_len, d_model):
    pe = torch.zeros(max_len, d_model)
    position = torch.arange(0, max_len).unsqueeze(1).float()  # (max_len, 1)
    # tensor([[0.],
        # [1.],
        # [2.],
        # [3.],
        # [4.],
        # [5.],
        # [6.],
        # [7.],
        # [8.],
        # [9.]]
    div_term = torch.exp(
        torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model)
    )
    # PE(pos,2i) = sin(pos/10000^(2i/d_model))
    # PE(pos,2i+1) = cos(pos/10000^(2i/d_model))
    # 每个维度用不同波长的正弦和余弦函数编码位置
    # 好处：不同位置的编码是唯一的，并且相对位置之间的关系可以通过简单的线性运算捕捉到
    # 每一维的值范围在 [-1, 1] 之间，保证不管序列多长，加到 Embedding 上的这份"位置信息"始终数量级可控
    # 像机械表的指针：每个指针以不同的速度旋转，组合起来可以唯一表示时间
    pe[:, 0::2] = torch.sin(position * div_term)  # 偶数维用 sin
    pe[:, 1::2] = torch.cos(position * div_term)  # 奇数维用 cos
    return pe

pe = get_positional_encoding(max_len, d_model)
print(pe[:3])  # 看看位置 0、1、2 分别编码成了什么
# tensor([[ 0.0000e+00,  1.0000e+00,  0.0000e+00,  1.0000e+00,  0.0000e+00,
#           1.0000e+00,  0.0000e+00,  1.0000e+00],
#         [ 8.4147e-01,  5.4030e-01,  9.9833e-02,  9.9500e-01,  9.9998e-03,
#           9.9995e-01,  1.0000e-03,  1.0000e+00],
#         [ 9.0930e-01, -4.1615e-01,  1.9867e-01,  9.8007e-01,  1.9999e-02,
#           9.9980e-01,  2.0000e-03,  1.0000e+00]])


# 位置编码 + 词向量的示例
torch.manual_seed(42)
embedding = torch.nn.Embedding(len(vocab), d_model)

def encode(sentence_tokens):
    ids = torch.tensor([vocab[t] for t in sentence_tokens])
    emb = embedding(ids)                 # (seq_len, d_model) —— 纯语义向量，位置无关
    pos_enc = pe[: len(sentence_tokens)] # 取出对应长度的位置编码
    return emb + pos_enc                 # 语义 + 位置，两者相加

cat_eat_fish = encode(["猫", "吃", "鱼"])
fish_eat_cat = encode(["鱼", "吃", "猫"])

print("猫吃鱼:\n", cat_eat_fish)
print("鱼吃猫:\n", fish_eat_cat)

# 猫吃鱼:
#  tensor([[ 1.9269,  2.4873,  0.9007, -1.1055,  0.6784, -0.2345, -0.0431, -0.6047],
#         [ 1.1973, -0.1463, -0.3935,  1.2365, -1.1009,  1.0915, -2.3159,  0.7832],
#         [ 0.5996, -0.8119,  1.0021,  0.3585, -0.5720,  0.9367, -0.8266,  1.3309]],
#        grad_fn=<AddBackward0>)
# 鱼吃猫:
#  tensor([[-0.3097,  0.6043,  0.8034,  0.3784, -0.5920,  0.9369, -0.8286,  1.3309],
#         [ 1.1973, -0.1463, -0.3935,  1.2365, -1.1009,  1.0915, -2.3159,  0.7832],
#         [ 2.8362,  1.0711,  1.0994, -1.1255,  0.6984, -0.2347, -0.0411, -0.6047]],
#        grad_fn=<AddBackward0>)