"""Random packet loss and corruption on sendto(), for testing without netem."""

import random


class ImpairedSocket:
    def __init__(self, sock, loss=0.0, corrupt=0.0, seed=None):
        if not 0.0 <= loss < 1.0:
            raise ValueError("loss must be in [0, 1)")
        if not 0.0 <= corrupt < 1.0:
            raise ValueError("corrupt must be in [0, 1)")
        self._sock = sock
        self.loss = loss
        self.corrupt = corrupt
        self._rng = random.Random(seed)
        self.dropped = 0
        self.corrupted = 0

    def sendto(self, data, addr):
        if self.loss and self._rng.random() < self.loss:
            self.dropped += 1
            return len(data)
        if self.corrupt and self._rng.random() < self.corrupt:
            data = bytearray(data)
            i = self._rng.randrange(len(data))
            data[i] ^= 1 << self._rng.randrange(8)
            data = bytes(data)
            self.corrupted += 1
        return self._sock.sendto(data, addr)

    def __getattr__(self, name):
        return getattr(self._sock, name)


def wrap(sock, loss=0.0, corrupt=0.0, seed=None):
    if loss == 0.0 and corrupt == 0.0:
        return sock
    return ImpairedSocket(sock, loss, corrupt, seed)
