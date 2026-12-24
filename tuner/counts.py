"""The counts of a feature set: positions x NF, White minus Black, about 65 values of a position are not 0.

A set is larger than the memory it should need, so the counts stay as extract.py stored them (4 bytes per value) and are read from the file block by
block, with one thread per core; each block becomes a float64 matrix for one product.  Training and validation positions are lists of rows, not copies.
A set written with extract.py --compress cannot be read in blocks: its counts are kept in memory, still 4 bytes per value."""
import os, zipfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import scipy.sparse as sp

BLOCK = 16384                   # stored positions per block
THREADS = min(8, os.cpu_count() or 1)


class FileArray:
    """a one-dimensional array of an uncompressed .npz; a slice is read from the file"""
    def __init__(self, path, name):
        with zipfile.ZipFile(path) as z:
            info = z.getinfo(name + ".npy")
            with z.open(info) as f:                                 # the whole array once: zipfile checks its checksum
                while f.read(1 << 22): pass
        with open(path, "rb") as f:
            f.seek(info.header_offset + 26); names = f.read(4)       # lengths of the file name and of the extra field in front of the data
            f.seek(info.header_offset + 30 + int.from_bytes(names[:2], "little") + int.from_bytes(names[2:], "little"))
            head = {1: np.lib.format.read_array_header_1_0, 2: np.lib.format.read_array_header_2_0}[np.lib.format.read_magic(f)[0]]
            (self.n,), _, self.dtype = head(f); self.start = f.tell()
        self.path, self.stat = path, self.now(path)

    @staticmethod
    def now(path): s = os.stat(path); return s.st_size, s.st_mtime_ns

    def __len__(self): return self.n

    def __getitem__(self, s):
        try:
            if self.now(self.path) == self.stat:
                a = np.fromfile(self.path, self.dtype, s.stop - s.start, offset=self.start + s.start * self.dtype.itemsize)
                if len(a) == s.stop - s.start: return a
        except OSError: pass
        raise SystemExit(f"{self.path} was changed, moved or removed while it was in use")


def stored(path, z, name):
    """the array `name` of the open .npz z = np.load(path): from the file on demand, or in memory when it is compressed"""
    with zipfile.ZipFile(path) as f: packed = f.getinfo(name + ".npy").compress_type != zipfile.ZIP_STORED
    return z[name] if packed else FileArray(path, name)


class Counts:
    """matrix in csr form (data, indices, indptr) with nf columns; rows = the stored positions that belong to this set, in any order and also
    repeated (None: all)"""
    def __init__(self, data, indices, indptr, nf, rows=None):
        if not len(data) == len(indices) == indptr[-1]: raise ValueError("the lengths of the counts do not match")
        self.data, self.indices, self.indptr, self.rows = data, indices, indptr, rows
        self.order = None                                           # places of the set, sorted by stored position; None: they are sorted
        self.once = True                                            # no position twice
        if rows is not None:
            step = np.diff(rows)
            if len(step) and step.min() < 0:
                self.order = np.argsort(rows, kind="stable"); step = np.diff(rows[self.order])
            self.sorted = rows if self.order is None else rows[self.order]; self.once = not len(step) or step.min() > 0
        self.shape = (len(indptr) - 1 if rows is None else len(rows), nf)

    @classmethod
    def of(cls, X):
        """from a scipy matrix"""
        X = sp.csr_matrix(X); return cls(X.data, X.indices, X.indptr, X.shape[1])

    def __getitem__(self, sel):
        """the positions sel (numbers or a mask)"""
        sel = np.asarray(sel); sel = np.flatnonzero(sel) if sel.dtype == bool else sel
        return Counts(self.data, self.indices, self.indptr, self.shape[1], sel if self.rows is None else self.rows[sel])

    def each(self, fn):
        """fn(M, at, r) for every block that holds positions of the set, the results in the order of the blocks.  M = the stored positions of the block (csr,
        float64), r = the ones that belong to the set (None: all), at = their places in the set"""
        n = len(self.indptr) - 1

        def work(a):
            b = min(n, a + BLOCK)
            if self.rows is None: at, r = slice(a, b), None
            else:
                lo, hi = np.searchsorted(self.sorted, (a, b))
                if lo == hi: return None
                at, r = slice(lo, hi) if self.order is None else self.order[lo:hi], self.sorted[lo:hi] - a
            p, q = int(self.indptr[a]), int(self.indptr[b])
            M = sp.csr_matrix((self.data[p:q].astype(np.float64), self.indices[p:q].astype(np.int32), (self.indptr[a:b + 1] - p).astype(np.int32)), shape=(b - a, self.shape[1]))
            return (fn(M, at, r),)
        with ThreadPoolExecutor(THREADS) as pool:
            return [x[0] for x in pool.map(work, range(0, n, BLOCK)) if x is not None]

    def __matmul__(self, W):
        """X @ W"""
        out = np.zeros((self.shape[0],) + W.shape[1:])

        def f(M, at, r): A = M @ W; out[at] = A if r is None else A[r]
        self.each(f); return out

    def tdot(self, G):
        """X' @ G for G with one row per position and two dimensions"""
        def f(M, at, r):
            if r is None: g = G[at]
            elif self.once: g = np.zeros((M.shape[0], G.shape[1])); g[r] = G[at]
            else: g = np.stack([np.bincount(r, G[at, c], M.shape[0]) for c in range(G.shape[1])], 1)
            return M.T @ g
        return sum(self.each(f), np.zeros((self.shape[1], G.shape[1])))

    def csr(self, cols=None, dtype=np.float64):
        """the set as a scipy matrix, only the columns cols if given"""
        def f(M, at, r):
            M = M if r is None else M[r]
            return (M if cols is None else M[:, cols]).astype(dtype)
        parts = self.each(f)
        if not parts: return sp.csr_matrix((0, self.shape[1] if cols is None else len(cols)), dtype=dtype)
        X = sp.vstack(parts, format="csr")
        return X if self.order is None else X[np.argsort(self.order)]

    def lens(self):
        """stored values per position"""
        n = np.diff(self.indptr); return n if self.rows is None else n[self.rows]

    def occurs(self):
        """positions of the set in which each column is stored"""
        return sum(self.each(lambda M, at, r: np.bincount((M if r is None else M[r]).indices, minlength=self.shape[1])), np.zeros(self.shape[1], np.int64))
