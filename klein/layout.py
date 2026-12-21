"""klein.layout — a FULLTREE reply's XML, unrolled into the dashboard's tree.

Pure parsing with no gateway state: ``parse_layout`` makes a ``TreeLayout``.
See docs/architecture.md, "Subtree unrolling".
"""

import dataclasses
import re
import xml.etree.ElementTree as ET
from collections import Counter

from .groot2_protocol import (
    BUILTIN_CATEGORIES,
    CATEGORY_SUBTREE,
    CATEGORY_UNDEFINED,
    NODE_CATEGORIES,
)

# Every other attribute is something the tree author wrote, shown as a port,
# including the underscored script hooks (`_skipIf`, `_while`, …).
STRUCTURAL_ATTRS = frozenset({"name", "ID", "uid", "_uid", "_fullpath"})


def collect_uids(node):
    uids = [] if node.get("uid") is None else [node["uid"]]
    for child in node.get("children", []):
        uids.extend(collect_uids(child))
    return uids


def extract_uid(element):
    """The element's ``_uid`` (or ``uid``) as an int, or None. ``ID`` is a
    subtree *name*, not a UID."""
    uid_str = element.get("_uid") or element.get("uid")
    if uid_str is not None and uid_str.lstrip("-").isdigit():
        return int(uid_str)
    return None


def extract_ports(element):
    return {
        key: value
        for key, value in element.attrib.items()
        if key not in STRUCTURAL_ATTRS
    }


def _model_entries(root):
    """``(registration name, entry)`` for each ``<TreeNodesModel>`` entry with an ``ID``."""
    for model in root.findall("TreeNodesModel"):
        for entry in model:
            registration_id = entry.get("ID")
            if registration_id:
                yield registration_id, entry


def parse_node_categories(root):
    """``{registration name: category}`` from ``<TreeNodesModel>``; tags that
    are not categories (``<MetadataFields>``) are skipped."""
    return {registration_id: entry.tag
            for registration_id, entry in _model_entries(root)
            if entry.tag in NODE_CATEGORIES}


# A <TreeNodesModel> port element's tag is its direction
# (xml_parsing.cpp :: addNodeModelToXML).
PORT_DIRECTIONS = {"input_port": "in", "output_port": "out", "inout_port": "inout"}

# The pre/post-condition hooks, run as scripts on the node's own board
# (tree_node.h :: PreCondNames, PostCondNames; bt_factory.cpp :: AssignConditions).
SCRIPT_HOOKS = frozenset({"_failureIf", "_successIf", "_skipIf", "_while",
                          "_onHalted", "_onFailure", "_onSuccess", "_post"})

# Builtin ports whose value is a script (script_node.h, script_condition.h,
# script_precondition.h :: loadExecutor -> ParseScript).
SCRIPT_PORTS = frozenset({("Script", "code"), ("ScriptCondition", "code"),
                          ("Precondition", "if")})

# Builtin ports whose plain value is a key *name*, not a literal: SetBlackboard
# writes `output_key` (set_blackboard_node.h :: tick), UnsetBlackboard removes
# `key` (unset_blackboard_node.h), and the entry-updated nodes watch `entry`
# ({key} or key: updated_action.cpp, updated_decorator.cpp).
KEY_NAME_PORTS = {
    ("SetBlackboard", "output_key"): "out",
    ("UnsetBlackboard", "key"): "out",
    ("WasEntryUpdated", "entry"): "in",
    ("SkipUnlessUpdated", "entry"): "in",
    ("WaitValueUpdate", "entry"): "in",
}

# A port with no model entry (a robot without <TreeNodesModel>)
UNKNOWN_DIRECTION = "inout"

# BT.CPP's script tokens (script_tokenizer.cpp): 'strings', numbers (a number
# swallows trailing identifier characters as garbage), identifiers starting
# with a letter, `_` or `@`, the two-character operators, then anything else.
_SCRIPT_TOKEN = re.compile(r"""
      '[^']*'?
    | \d[\w.]*
    | (?P<name>[A-Za-z_@]\w*)
    | (?P<op>:=|\+=|-=|\*=|/=|==|!=|<=|>=|&&|\|\||\.\.|=)
    | \S
""", re.VERBOSE)
_ENUM_LIKE = re.compile(r"[A-Z][A-Z0-9_]+")    # registered enums are not keys


def parse_port_models(root):
    """``{registration name: {port: (direction, type)}}`` from
    ``<TreeNodesModel>``. The type is for display only: its spelling varies
    by compiler."""
    models = {}
    for registration_id, entry in _model_entries(root):
        ports = models.setdefault(registration_id, {})
        for port in entry:
            if port.tag in PORT_DIRECTIONS and port.get("name"):
                ports[port.get("name")] = (PORT_DIRECTIONS[port.tag], port.get("type") or None)
    return models


def script_references(code):
    """Best-effort ``[(key, dir, start, end)]`` a script reads and writes.

    ALL_CAPS names are BT.CPP's convention for registered scripting enums,
    which shadow keys (operators.hpp :: ExprName). No grammar: a malformed
    script still yields its names.
    """
    tokens = list(_SCRIPT_TOKEN.finditer(code))
    refs = []
    for i, m in enumerate(tokens):
        name = m.group("name")
        if not name or name in ("true", "false") or _ENUM_LIKE.fullmatch(name):
            continue
        following = tokens[i + 1].group("op") if i + 1 < len(tokens) else None
        if following in (":=", "="):
            direction = "out"
        elif following in ("+=", "-=", "*=", "/="):
            direction = "inout"
        else:
            direction = "in"
        refs.append((name, direction, m.start("name"), m.end("name")))
    return refs


def blackboard_pointer(value):
    """The key inside ``{key}`` (outer spaces allowed), else None
    (tree_node.cpp :: isBlackboardPointer)."""
    value = value.strip(" ")
    if len(value) >= 3 and value[0] == "{" and value[-1] == "}":
        return value[1:-1]
    return None


def _trimmed(value, chars=None):
    """``(start, end)`` of ``value`` without its outer ``chars``."""
    return len(value) - len(value.lstrip(chars)), len(value.rstrip(chars))


def _merge_direction(a, b):
    return a if a == b else "inout"


def _merge_into(directions, key, direction):
    prev = directions.get(key)
    directions[key] = direction if prev is None else _merge_direction(prev, direction)


class _Scope:
    """One blackboard as BT.CPP builds it for a subtree instance
    (xml_parsing.cpp :: recursivelyCreateSubtree): its name, its parent, the explicit remaps
    ``{internal: external}``, the ports set to a literal, and ``_autoremap``."""

    def __init__(self, board, parent=None, remap=None, literals=(), autoremap=False):
        self.board = board
        self.parent = parent
        self.remap = remap or {}
        self.literals = frozenset(literals)
        self.autoremap = autoremap

    def resolve(self, key):
        """``(board, key)`` per Blackboard::getEntry."""
        scope, key = self.landing(key)
        return scope.board, key

    def landing(self, key):
        scope = self
        while True:
            if key.startswith("@"):                     # always the root board
                while scope.parent is not None:
                    scope = scope.parent
                return scope, key[1:]
            if scope.parent is None or key in scope.literals:
                return scope, key                       # stored locally
            if key in scope.remap:
                scope, key = scope.parent, scope.remap[key]
            elif scope.autoremap and not key.startswith("_"):
                scope = scope.parent                    # IsPrivateKey keys stay
            else:
                return scope, key

    def created_here(self, key):
        """Whether an entry for ``key`` landing here says this subtree board
        is not autoremapped (literals and private keys stay either way)."""
        return self.parent is not None and key not in self.literals and not key.startswith("_")


class _Bindings:
    """One node's bindings, one per (port, board, key), directions merged
    (``x := x + 1`` is inout), with the spans that name the key."""

    def __init__(self):
        self.by_ref = {}
        self.spans = {}
        self.types = {}

    def add(self, port, direction, board_key, span, port_type=None):
        ref = (port, *board_key)
        _merge_into(self.by_ref, ref, direction)
        self.spans.setdefault(ref, set()).add(span)
        if port_type:
            self.types[ref] = port_type

    def merge_boards_into(self, directions):
        for (_port, board, key), direction in self.by_ref.items():
            _merge_into(directions, (board, key), direction)

    def as_list(self):
        out = []
        for ref, direction in self.by_ref.items():
            port, board, key = ref
            binding = {"port": port, "dir": direction, "board": board, "key": key,
                       "at": [list(span) for span in sorted(self.spans[ref])]}
            if ref in self.types:
                binding["type"] = self.types[ref]
            out.append(binding)
        return out


def _category_for(element, node_categories):
    """One element's category, most authoritative source first; never
    guessed from the tree's shape (docs/protocol.md)."""
    tag = element.tag
    if tag in NODE_CATEGORIES:
        return tag
    return (node_categories.get(tag)
            or BUILTIN_CATEGORIES.get(tag)
            or CATEGORY_UNDEFINED)


def extract_blackboard_names(root):
    """The blackboard names to ask the robot for, in tree order.

    The publisher names each board by its instance path, else its tree ID
    (groot2_publisher.cpp, constructor): each ``<BehaviorTree>`` block's
    ``_fullpath``, not the ``<SubTree>``'s, which differs when the name
    equals the ID (``Work::2`` for the instance ``Work``).
    """
    names = []
    seen = set()
    for element in root.findall(".//BehaviorTree"):
        name = element.get("_fullpath") or element.get("ID")
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


class _Unroller:
    """One unrolling of one tree, and what it learns on the way."""

    def __init__(self, blocks, node_categories, port_models, generation,
                 autoremapped=frozenset()):
        self.blocks = blocks
        self.node_categories = node_categories
        self.port_models = port_models
        self.generation = generation
        self.inferred = autoremapped                    # boards autoremapped, from a dump
        self.node_seq = 0                               # per-tree node counter (uid may be null)
        self.autoremapped = set()                       # boards treated as autoremapped
        self.created = {}                               # subtree board -> {key}: entries made there

    def _next_id(self):
        """A node id unique across handshakes: the generation prefix keeps
        two trees' ids disjoint for the dashboard's keyed join."""
        self.node_seq += 1
        return f"{self.generation}:{self.node_seq}"

    def _bindings(self, registration_id, ports, scope, bindings):
        model = self.port_models.get(registration_id, {})
        for port, value in ports.items():
            pointer = blackboard_pointer(value)
            if pointer is None and (port in SCRIPT_HOOKS
                                    or (registration_id, port) in SCRIPT_PORTS):
                for key, direction, start, end in script_references(value):
                    bindings.add(port, direction, scope.resolve(key), (start, end))
                continue
            if value in ("{=}", "="):                   # tree_node.cpp :: getRemappedKey
                key, span = port, (0, len(value))
            elif pointer is not None:
                key, span = pointer, _trimmed(value, " ")
            elif (registration_id, port) in KEY_NAME_PORTS and value.strip():
                bindings.add(port, KEY_NAME_PORTS[registration_id, port],
                             scope.resolve(value.strip()), _trimmed(value))
                continue
            else:
                continue                                # a literal: no entry
            direction, port_type = model.get(port, (UNKNOWN_DIRECTION, None))
            bindings.add(port, direction, self._create_entry(scope, key, port), span, port_type)

    def _create_entry(self, scope, key, port):
        """``(board, key)`` of a ``{key}`` port's entry, which BT.CPP creates
        as it builds the tree (xml_parsing.cpp :: createNodeFromXML). Hooks
        are not ports and create nothing."""
        landed, key = scope.landing(key)
        if port not in SCRIPT_HOOKS and landed.created_here(key):
            self.created.setdefault(landed.board, set()).add(key)
        return landed.board, key

    def unroll_node(self, element, scope, beneath, expanding=frozenset()):
        """Convert a layout element into a nested dict. ``expanding`` guards
        against cyclic subtree references; ``beneath`` collects
        ``{(board, key): dir}`` over this node and its descendants."""
        if element.tag == "SubTree":
            return self._unroll_subtree(element, scope, beneath, expanding)
        node_type = element.tag
        ports = extract_ports(element)
        bindings = _Bindings()
        registration_id = element.get("ID") if node_type in NODE_CATEGORIES else node_type
        self._bindings(registration_id, ports, scope, bindings)
        bindings.merge_boards_into(beneath)
        return {
            "id": self._next_id(),
            "uid": extract_uid(element),
            "type": node_type,
            "category": _category_for(element, self.node_categories),
            "name": element.get("name") or node_type,
            "ports": ports,
            "bindings": bindings.as_list(),
            "children": [self.unroll_node(child, scope, beneath, expanding)
                         for child in element],
        }

    def _unroll_subtree(self, element, scope, beneath, expanding):
        """A ``<SubTree>`` reference: keeps its own UID and gains its
        ``<BehaviorTree>`` block as its child."""
        ports = extract_ports(element)
        bindings = _Bindings()
        subtree_id = element.get("ID")
        # The block's _fullpath, as the publisher names the board.
        block_path, subtree_root = self.blocks.instance(subtree_id, element.get("_fullpath"))
        board = block_path or element.get("_fullpath") or subtree_id
        child_scope = self._subtree_scope(board, ports, scope)
        # The SubTree node itself sits on the parent's board: its hooks run
        # there, and each remap names a parent key.
        hooks = {p: v for p, v in ports.items() if p in SCRIPT_HOOKS}
        self._bindings("SubTree", hooks, scope, bindings)
        node = {
            "id": self._next_id(),
            "uid": extract_uid(element),
            "type": "SubTree",
            "category": CATEGORY_SUBTREE,
            "name": element.get("name") or subtree_id or "SubTree",
            "subtree_id": subtree_id,
            "is_subtree_root": True,
            "board": board,
            "ports": ports,
            "children": [],
        }
        inner = {}
        if subtree_root is not None and subtree_id not in expanding:
            node["children"] = [self.unroll_node(
                subtree_root, child_scope, inner, expanding | {subtree_id})]
        # A remap's direction is what the subtree does with it: the merged
        # directions of the inner bindings that land on the same entry.
        for port, key in child_scope.remap.items():
            target = scope.resolve(key)
            bindings.add(port, inner.get(target, UNKNOWN_DIRECTION), target,
                         _trimmed(ports[port], " "))
        bindings.merge_boards_into(beneath)
        for board_key, direction in inner.items():
            _merge_into(beneath, board_key, direction)
        node["bindings"] = bindings.as_list()
        return node

    def _subtree_scope(self, board, ports, parent):
        """The subtree instance's blackboard, as recursivelyCreateSubtree sets
        it up; non-port names (IsAllowedPortName) are skipped. FULLTREE never
        carries ``_autoremap``, so a board in ``inferred`` is autoremapped too."""
        remap, literals, autoremap = {}, [], board in self.inferred
        for port, value in ports.items():
            if value == "{=}":
                value = "{" + port + "}"
            if port == "_autoremap":
                autoremap = autoremap or value in ("1", "true", "TRUE", "True")
                continue
            if not port[:1].isalpha():
                continue
            key = blackboard_pointer(value)
            if key is None:
                literals.append(port)
            else:
                remap[port] = key
        if autoremap:
            self.autoremapped.add(board)
        return _Scope(board, parent, remap, literals, autoremap)


class _Blocks:
    """The ``<BehaviorTree>`` blocks of a FULLTREE, by ID and by ``_fullpath``:
    one block per subtree *instance* (xml_parsing.cpp :: addTreeToXML)."""

    def __init__(self, root):
        self.by_id = {}                 # tree ID -> [(block _fullpath, root element)]
        self.taken = {}                 # tree ID -> references unrolled so far
        for bt_block in root.findall(".//BehaviorTree"):
            tree_id = bt_block.get("ID")
            if tree_id:
                children = list(bt_block)
                self.by_id.setdefault(tree_id, []).append(
                    (bt_block.get("_fullpath"), children[0] if children else None))
        entries = [entry for same_id in self.by_id.values() for entry in same_id]
        uses = Counter(path for path, _element in entries)
        # A path two blocks share (BT.CPP before 4.8.4) settles nothing.
        self.by_path = {path: (path, element) for path, element in entries
                        if path and uses[path] == 1}

    def first(self, tree_id):
        return self.by_id.get(tree_id, [(None, None)])[0]

    def instance(self, tree_id, path):
        """``(_fullpath, root element)`` of the block a ``<SubTree>`` expands.

        By its ``_fullpath``, else the n-th reference of an ID takes the n-th
        block: BT.CPP lists them in creation order, depth first, the order
        klein unrolls in.
        """
        nth = self.taken.get(tree_id, 0)
        self.taken[tree_id] = nth + 1
        if path in self.by_path:
            return self.by_path[path]
        same_id = self.by_id.get(tree_id)
        return same_id[min(nth, len(same_id) - 1)] if same_id else (None, None)


def unroll_tree(root, node_categories, generation, autoremapped=frozenset()):
    """``(tree, unroller)`` of a parsed FULLTREE ``root``; ``ValueError``
    when it has no usable ``<BehaviorTree>`` block."""
    blocks = _Blocks(root)
    first_tree_id = next(iter(blocks.by_id), None)

    main_tree_id = root.get("main_tree_to_execute") or first_tree_id
    if main_tree_id not in blocks.by_id:
        main_tree_id = first_tree_id
    main_path, main_root = blocks.first(main_tree_id)

    if main_root is None:
        raise ValueError("layout XML contains no usable <BehaviorTree> block")

    # Real robots leave the root's _fullpath empty: the tree ID, as in
    # extract_blackboard_names.
    root_board = main_path or main_tree_id
    unroller = _Unroller(blocks, node_categories, parse_port_models(root), generation,
                         autoremapped)
    tree = unroller.unroll_node(main_root, _Scope(root_board), {})
    tree["root_tree_id"] = main_tree_id
    tree["board"] = root_board
    return tree, unroller


@dataclasses.dataclass(frozen=True, eq=False)
class TreeLayout:
    """One parsed FULLTREE XML. Segments recorded while the XML is unchanged
    share one, which groups them into one tree run (compared by identity)."""
    generation: int             # prefixes every node id
    xml: str
    tree: dict
    uids: list                  # sorted
    node_count: int             # uid or not
    categories: dict
    blackboard_names: list
    autoremapped: frozenset = frozenset()   # subtree boards whose keys go to the parent

    @property
    def size(self):
        """The state's length: max uid + 1."""
        return self.uids[-1] + 1 if self.uids else 1

    @property
    def blackboard_request(self):
        return ";".join(self.blackboard_names).encode("utf-8")


def parse_layout(xml, generation, boards=None):
    """The ``TreeLayout`` of a FULLTREE reply's ``xml``. ``boards``, the
    robot's first blackboard dump, tells which subtrees are autoremapped,
    which the XML can't. Raises ``ET.ParseError`` or ``ValueError``."""
    root = ET.fromstring(xml)
    categories = parse_node_categories(root)
    autoremapped = frozenset()
    while True:
        tree, unroller = unroll_tree(root, categories, generation, autoremapped)
        more = autoremapped | infer_autoremap(unroller.created, boards or {})
        if more == autoremapped:
            break
        autoremapped = more
    return TreeLayout(generation, xml, tree, sorted(collect_uids(tree)), unroller.node_seq,
                      categories, extract_blackboard_names(root),
                      frozenset(unroller.autoremapped))


def infer_autoremap(created, boards):
    """The subtree boards the dump ``boards`` shows to be autoremapped.

    BT.CPP creates an entry for every ``{key}`` port as it builds the tree
    and the dump lists every entry, so a dumped board holding none of the
    keys ``created`` says were made there sent them on
    (``Blackboard::createEntryImpl``). Each pass reveals the next level up.
    The limit: a subtree whose every such key was unset reads as autoremapped.
    """
    return frozenset(board for board, keys in created.items()
                     if board in boards and not keys & set(boards[board]))
