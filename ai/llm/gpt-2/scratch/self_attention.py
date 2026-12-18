import torch
import torch.nn.functional as F

# 猫吃鱼，d_model = 8
# X: 经过 Embedding + Positional Encoding 之后的输入，形状 (3, 8)
X = torch.randn(3, 8)

d_model = 8
d_k = 8  # 单头注意力，先不拆分维度

W_q = torch.nn.Linear(d_model, d_k, bias=False)
W_k = torch.nn.Linear(d_model, d_k, bias=False)
W_v = torch.nn.Linear(d_model, d_k, bias=False)

Q = W_q(X)   # (3, 8)
K = W_k(X)   # (3, 8)
V = W_v(X)   # (3, 8)

# 第一步：算相似度
scores = Q @ K.T                      # (3, 3)

# 第二步：缩放
scores = scores / (d_k ** 0.5)

# 第三步：归一化成权重
attn_weights = F.softmax(scores, dim=-1)   # (3, 3)，每一行加起来等于 1

# 第四步：加权求和
output = attn_weights @ V             # (3, 8)

print("注意力权重矩阵：\n", attn_weights)
print("输出：\n", output)

# 注意力权重矩阵：
#  tensor([[0.4206, 0.4824, 0.0969], # 猫对猫、猫对吃、猫对鱼的注意力权重
#         [0.4279, 0.3855, 0.1866], # 吃对猫、吃对吃、吃对鱼的注意力权重
#         [0.1460, 0.2206, 0.6334]], grad_fn=<SoftmaxBackward0>) # 鱼对猫、鱼对吃、鱼对鱼的注意力权重
# 输出：
#  tensor([[ 0.4488, -0.4941, -0.5409, -0.3832, -0.6623,  0.1092,  0.2729, -0.8069],
#         [ 0.4077, -0.2860, -0.4691, -0.3201, -0.4801,  0.1073,  0.2373, -0.6749],
#         [ 0.3154,  0.5136, -0.2596, -0.2581,  0.4895,  0.3111, -0.0220,  0.0131]],
#        grad_fn=<MmBackward0>)