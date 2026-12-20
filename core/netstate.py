"""Up/down and quality state of every switch and link, plus the routing graph built from it."""
import networkx as nx

from .topology import LINKS, SWITCHES, link_id


class NetState:
    def __init__(self):
        self.switch_up = {s: True for s in SWITCHES}
        self.links = {}
        for a, b, bw, delay, kind in LINKS:
            self.links[link_id(a, b)] = {
                "id": link_id(a, b), "a": a, "b": b, "bw": bw, "delay": delay, "kind": kind,
                "up": True, "loss": 0.0, "delay_mult": 1.0,
            }

    # ---- queries -------------------------------------------------------
    def link(self, a, b):
        return self.links[link_id(a, b)]

    def has_link(self, a, b):
        return link_id(a, b) in self.links

    def link_usable(self, a, b):
        if not self.has_link(a, b):
            return False
        return self.link(a, b)["up"] and self.switch_up[a] and self.switch_up[b]

    def eff_delay(self, a, b):
        L = self.link(a, b)
        return L["delay"] * L["delay_mult"]

    def graph(self):
        G = nx.Graph()
        G.add_nodes_from(s for s, up in self.switch_up.items() if up)
        for L in self.links.values():
            if self.link_usable(L["a"], L["b"]):
                G.add_edge(L["a"], L["b"], delay=L["delay"] * L["delay_mult"], bw=L["bw"])
        return G

    def path_usable(self, path):
        if not path or not all(self.switch_up[s] for s in path):
            return False
        return all(self.link_usable(a, b) for a, b in zip(path, path[1:]))

    def first_break(self, path):
        """Index i of the first hop path[i]->path[i+1] that is unusable, or -1."""
        if not self.switch_up[path[0]]:
            return 0
        for i, (a, b) in enumerate(zip(path, path[1:])):
            if not self.link_usable(a, b):
                return i
        return -1

    def links_down(self):
        return sum(1 for L in self.links.values() if not self.link_usable(L["a"], L["b"]))

    def switches_down(self):
        return [s for s, up in self.switch_up.items() if not up]

    def is_pristine(self):
        return all(self.switch_up.values()) and all(
            L["up"] and L["loss"] == 0 and L["delay_mult"] == 1 for L in self.links.values())

    # ---- mutations -----------------------------------------------------
    def set_link(self, a, b, up):
        self.link(a, b)["up"] = up

    def set_switch(self, s, up):
        self.switch_up[s] = up

    def degrade_link(self, a, b, loss, delay_mult):
        L = self.link(a, b)
        L["loss"], L["delay_mult"] = loss, delay_mult

    def restore_all(self):
        for s in self.switch_up:
            self.switch_up[s] = True
        for L in self.links.values():
            L["up"], L["loss"], L["delay_mult"] = True, 0.0, 1.0
