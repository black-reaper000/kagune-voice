"""Read standard RVC FlatL2/IVFFlat files as bounded arrays. Search directly on CUDA."""
import struct

import numpy as np
import torch

from networks import DEVICE


def rows(path, dim):
    def check(ok):
        if not ok:
            raise ValueError("Expected a matching FAISS FlatL2 or IVF Flat added_*.index file.")

    with path.open("rb") as f:
        size = path.stat().st_size
        check(45 <= size <= 1024**3)
        header = f.read(37)
        magic, width, n = struct.unpack_from("<4sIQ", header)
        if width != dim:
            raise ValueError(f"This voice needs a {dim}-dimensional index.")
        if not n:
            raise ValueError("Empty index. Choose the added_ version or leave it out.")
        check(n*dim*4 <= size)
        if magic == b"IxF2":
            check(size == 45+n*dim*4)
            f.seek(45)
            counts = [n]
        else:
            check(magic == b"IwFl")
            lists, _ = struct.unpack("<QQ", f.read(16))
            check(0 < lists <= 1000000 and f.read(4) == b"IxF2")
            # Flat centroid header, float32 centroids, empty direct map
            f.seek(53 + 45 + lists*dim*4 + 9)
            check(f.read(4) == b"ilar")
            buckets, stride, scheme, length = struct.unpack("<QQ4sQ", f.read(28))
            check(buckets == lists and stride == dim*4 and length <= 2*lists)
            sizes = np.fromfile(f, "<u8", count=length)
            check(len(sizes) == length)
            if scheme == b"sprs":
                check(length % 2 == 0)
                sizes = sizes[1::2]
            else:
                check(scheme == b"full" and length == lists)
            counts = [int(k) for k in sizes if k]
            check(sum(counts) == n and size == f.tell() + n*(dim*4+8))
        result = np.empty((n, dim), np.float32)
        start = 0
        for count in counts:
            target = result[start:start+count]
            check(f.readinto(target) == target.nbytes)
            if magic == b"IwFl":
                f.seek(8*count, 1)
            start += count
        for i in range(0, n, 8192):
            check(np.max(np.abs(result[i:i+8192])) < 10000)
        return result


class Bank:
    def __init__(self, path, dim):
        self.x = torch.from_numpy(rows(path, dim)).to(DEVICE)
        self.norm = torch.linalg.vector_norm(self.x, dim=1).square()

    def mix(self, features, ratio):
        chunks = []
        for q in features[0].float().split(48):
            distances = torch.addmm(self.norm, q, self.x.T, alpha=-2)
            distances += (q*q).sum(1, keepdim=True)
            d, idx = distances.topk(min(8, len(self.x)), largest=False)
            weights = d.clamp_min(1e-5).pow(-2)
            weights /= weights.sum(1, keepdim=True)
            chunks.append((self.x[idx] * weights.unsqueeze(-1)).sum(1))
        retrieved = torch.cat(chunks)[None].to(features)
        return torch.lerp(features, retrieved, ratio)
