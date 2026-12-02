"""A game tree containing a starting position and preserved move variations.

Pure Python: no Qt, engine process, or chess-rule implementation.
Node IDs identify occurrences, not just FENs: transpositions remain distinct.
"""
from dataclasses import dataclass, replace
from models import Move, PositionSnapshot


@dataclass(frozen=True)
class GameNode:
    node_id: int
    position: PositionSnapshot
    parent_id: int | None = None
    move: Move | None = None
    children: tuple[int, ...] = ()


@dataclass(frozen=True)
class NodeAnnotations:
    comment: str = ''
    starting_comment: str = ''
    nags: tuple[int, ...] = ()


class GameTree:
    """The first child is the main continuation; promotion explicitly reorders it.

    Preferred children remember the last visited variation for Next/Last.
    This choice does not reorder the children or replace the main line.
    """

    def __init__(self, starting_position: PositionSnapshot, headers=None):
        self._nodes = {0: GameNode(0, starting_position)}
        self._current_id = 0
        self._next_node_id = 1  # IDs must never be reused after deletion.
        self._preferred = {}
        self.headers = dict(headers or {})
        self._annotations = {}

    @property
    def root(self):
        return self._nodes[0]

    @property
    def current(self):
        return self._nodes[self._current_id]

    def __len__(self):
        return len(self._nodes)

    def node(self, node_id: int) -> GameNode:
        return self._nodes[node_id]

    def path_to(self, node_id: int) -> tuple[GameNode, ...]:
        """Root-to-node move occurrences, excluding the root itself."""
        path = []
        node = self.node(node_id)
        while node.parent_id is not None:
            path.append(node)
            node = self.node(node.parent_id)
        return tuple(reversed(path))

    def select(self, node_id: int):
        """Select a known node and remember the route used to reach it."""
        path = self.path_to(node_id)  # Validate before changing selection.
        for node in path:
            self._preferred[node.parent_id] = node.node_id
        self._current_id = node_id

    def child_for_move(self, parent_id: int, uci: str) -> GameNode | None:
        for child_id in self.node(parent_id).children:
            child = self.node(child_id)
            if child.move.uci == uci:
                return child
        return None

    def add_child(self, parent_id: int, move: Move,
                  position: PositionSnapshot) -> GameNode:
        """Record an accepted move; reuse the same parent's existing move.

        The caller/referee must establish legality. An inconsistent snapshot
        for an existing move is rejected rather than silently overwriting it.
        """
        parent = self.node(parent_id)
        existing = self.child_for_move(parent_id, move.uci)
        if existing is not None:
            if existing.position.fen != position.fen:
                raise ValueError('Existing move has a different resulting FEN')
            return existing
        node_id = self._next_node_id
        self._next_node_id += 1
        child = GameNode(node_id, position, parent_id, move)
        self._nodes[node_id] = child
        self._nodes[parent_id] = replace(parent, children=parent.children + (node_id,))
        return child

    def subtree_ids(self, node_id: int) -> frozenset[int]:
        """All occurrences below this move, including every side variation."""
        stack = [self.node(node_id).node_id]
        found = set()
        while stack:
            ident = stack.pop()
            found.add(ident)
            stack.extend(self.node(ident).children)
        return frozenset(found)

    def is_mainline(self, node_id: int) -> bool:
        return all(self.node(node.parent_id).children[0] == node.node_id
                   for node in self.path_to(node_id))

    def delete_subtree(self, node_id: int) -> frozenset[int]:
        """Delete a move and descendants. Other branches and annotations survive."""
        node = self.node(node_id)
        if node.parent_id is None:
            raise ValueError('The starting position cannot be deleted')
        changes_mainline = self.is_mainline(node_id)
        removed = self.subtree_ids(node_id)
        parent = self.node(node.parent_id)
        self._nodes[parent.node_id] = replace(parent, children=tuple(
            child for child in parent.children if child not in removed))
        self._preferred = {key: value for key, value in self._preferred.items()
                           if key not in removed and value not in removed}
        for ident in removed:
            del self._nodes[ident]
            self._annotations.pop(ident, None)
        if self._current_id in removed:
            self.select(parent.node_id)
        if changes_mainline:
            self.headers['Result'] = '*'
        return removed

    def promote_to_mainline(self, node_id: int) -> bool:
        """Promote the selected route, including any nested variation ancestors.

        Reorder siblings without deleting the former main line or changing
        the displayed position. Next/Last remember the promoted route.
        """
        path = self.path_to(node_id)
        changed = False
        for node in path:
            parent = self.node(node.parent_id)
            if parent.children[0] != node.node_id:
                siblings = (node.node_id,) + tuple(c for c in parent.children if c != node.node_id)
                self._nodes[parent.node_id] = replace(parent, children=siblings)
                changed = True
            self._preferred[parent.node_id] = node.node_id
        if changed:
            self.headers['Result'] = '*'
        return changed

    def next_id(self, node_id: int | None = None) -> int | None:
        node = self.current if node_id is None else self.node(node_id)
        if not node.children:
            return None
        return self._preferred.get(node.node_id, node.children[0])

    def last_id(self) -> int:
        node_id = self.current.node_id
        while (next_id := self.next_id(node_id)) is not None:
            node_id = next_id
        return node_id

    def mainline(self) -> tuple[GameNode, ...]:
        """The first-child line, independent of navigation choices."""
        nodes = []
        node = self.root
        while node.children:
            node = self.node(node.children[0])
            nodes.append(node)
        return tuple(nodes)

    def iter_nodes(self):
        """Preorder traversal; parents appear before children without recursion."""
        stack = [0]
        while stack:
            node = self.node(stack.pop())
            yield node
            stack.extend(reversed(node.children))

    def label(self, node_id: int) -> str:
        node = self.node(node_id)
        if node.parent_id is None:
            return 'Starting position'
        before = self.node(node.parent_id).position
        number = before.fen.split()[5]
        separator = '.' if before.turn == 'w' else '...'
        return f'{number}{separator} {node.move.san or node.move.uci}'

    def annotations(self, node_id: int) -> NodeAnnotations:
        self.node(node_id)
        return self._annotations.get(node_id, NodeAnnotations())

    def annotate(self, node_id: int, *, comment='', starting_comment='', nags=()):
        """Merge annotations when identical imported continuations converge."""
        old = self.annotations(node_id)
        def merge(first, second):
            return '\n'.join(part for part in (first, second) if part)
        self._annotations[node_id] = NodeAnnotations(
            merge(old.comment, comment), merge(old.starting_comment, starting_comment),
            tuple(sorted(set(old.nags) | set(nags))),
        )
