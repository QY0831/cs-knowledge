import torch
import torch.nn as nn

vocab_size = 30
embedding_dim = 8
embedding = nn.Embedding(vocab_size, embedding_dim)
input_indices = torch.tensor([1, 2, 3, 4]) # token ID provided by Tokenizer
vectors = embedding(input_indices)

print(vectors.shape)
print(vectors)

# torch.Size([4, 8])
# tensor([[ 1.4222, -0.7678,  0.2027, -0.0933, -1.6374, -0.4809,  0.4364, -0.0132],
#         [ 0.2596, -0.0186, -0.4508,  0.0423,  0.0398,  0.7239,  0.5900,  0.4769],
#         [-0.6789,  0.4156, -0.3545, -0.4991,  1.2230, -0.4605, -0.2244, -1.4858],
#         [-2.0520, -1.4548,  0.2470, -0.4391, -1.2559,  0.3823,  1.4532, -0.5145]],
#        grad_fn=<EmbeddingBackward0>)