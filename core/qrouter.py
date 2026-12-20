"""Q-learning router (Unit V: intelligent routing with reinforcement learning).

Q-routing formulation (Boyan & Littman): Q[d][x][y] is the learned cost of
reaching destination d from switch x when the next hop is neighbour y.

    Q[d][x][y] <- Q + alpha * (cost(x, y) + min_z Q[d][y][z] - Q)

The cost of a link is what the controller observes on it: delay (including
queueing from utilisation) plus a penalty for packet loss. Plain Dijkstra only
sees configured delay, so it walks straight into lossy or congested links; the
Q-router learns to avoid them. The Q table is kept between trainings (warm
start), so after a topology change it re-converges in a few dozen episodes.
"""
import random
import time

OPTIMISTIC = 0.0     # optimistic initial value encourages exploration
DEAD_END = 1e6


class QRouter:
    def __init__(self, alpha=0.6, epsilon=0.2, seed=1):
        self.alpha, self.epsilon = alpha, epsilon
        self.rng = random.Random(seed)
        self.Q = {}
        self.total_episodes = 0
        self.last_train_ms = 0.0
        self.last_episodes = 0

    def _best(self, Qd, G, y, dst):
        if y == dst:
            return 0.0
        q = Qd.get(y, {})
        nbrs = list(G.neighbors(y))
        if not nbrs:
            return DEAD_END
        return min(q.get(z, OPTIMISTIC) for z in nbrs)

    def train(self, G, cost, dests, episodes=200, max_steps=40):
        t0 = time.perf_counter()
        nodes = list(G.nodes)
        if not nodes:
            return
        for dst in dests:
            if dst not in G:
                continue
            Qd = self.Q.setdefault(dst, {})
            for _ in range(episodes):
                x = self.rng.choice(nodes)
                for _ in range(max_steps):
                    if x == dst:
                        break
                    nbrs = list(G.neighbors(x))
                    if not nbrs:
                        break
                    q = Qd.setdefault(x, {})
                    for stale in [k for k in q if k not in G[x]]:
                        del q[stale]
                    if self.rng.random() < self.epsilon:
                        y = self.rng.choice(nbrs)
                    else:
                        y = min(nbrs, key=lambda n: q.get(n, OPTIMISTIC))
                    target = cost(x, y) + self._best(Qd, G, y, dst)
                    old = q.get(y, OPTIMISTIC)
                    q[y] = old + self.alpha * (target - old)
                    x = y
        self.total_episodes += episodes * len(dests)
        self.last_episodes = episodes * len(dests)
        self.last_train_ms = (time.perf_counter() - t0) * 1000

    def path(self, G, src, dst):
        if src not in G or dst not in G:
            return None
        Qd = self.Q.get(dst)
        if Qd is None:
            return None
        path, seen, x = [src], {src}, src
        while x != dst:
            q = Qd.get(x, {})
            options = [n for n in G.neighbors(x) if n not in seen and n in q]
            if not options:
                return None
            x = min(options, key=lambda n: q[n])
            path.append(x)
            seen.add(x)
        return path

    def path_cost(self, cost, path):
        return sum(cost(a, b) for a, b in zip(path, path[1:]))
