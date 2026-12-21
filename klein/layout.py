"""klein.layout — a FULLTREE reply's XML, unrolled into the dashboard's tree.

Pure parsing with no gateway state: ``parse_layout`` turns the XML into a
``TreeLayout`` holding the node categories and port directions from
``<TreeNodesModel>``, every ``<SubTree>`` reference stitched in place of its
``<BehaviorTree>`` definition (``unroll_tree``), each node's uid, ports and
blackboard bindings, and the blackboard names to ask the robot for. Given
the robot's first blackboard dump it also binds the subtrees the dump shows
are autoremapped (``infer_autoremap``), which the XML never says. The
gateway calls it per handshake that brings a new XML, without and then with
that dump (and per opened file, with its sidecar's first sample), and keeps
the result.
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

# Structural attributes: klein renders these itself (name, ID) or uses them
# to wire the tree up (_uid, _fullpath). Everything else the robot stamped
# on the element is a port the tree author wrote — a Precondition's `if`, a
# RetryUntilSuccessful's `num_attempts`, a Switch's cases, a subtree's port
# remapping — and is what the node card shows. That includes the scripting
# hooks BT.CPP serializes out of a node's pre/post-conditions (`_skipIf`,
# `_while`, `_onSuccess`, …): underscored, but the author's writing.
STRUCTURAL_ATTRS = frozenset({"name", "ID", "uid", "_uid", "_fullpath"})


def collect_uids(node):
    """Every non-null node uid in an unrolled tree."""
    uids = [] if node.get("uid") is None else [node["uid"]]
    for child in node.get("children", []):
        uids.extend(collect_uids(child))
    return uids


def extract_uid(element):
    """Return the integer node UID from a layout element, or None.

    BehaviorTree.CPP embeds the runtime UID as the ``_uid`` attribute
    (``uid`` is accepted as a fallback). The ``ID`` attribute is a subtree
    *name*, not a UID, so it must not shadow ``_uid``.
    """
    uid_str = element.get("_uid") or element.get("uid")
    if uid_str is not None and uid_str.lstrip("-").isdigit():
        return int(uid_str)
    return None


def extract_ports(element):
    """Return the element's port attributes, in document order."""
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
    """Return ``{registration name: category}`` from ``<TreeNodesModel>``.

    An entry's tag is the category and its ``ID`` is the registration name
    instance elements use as their own tag — see docs/protocol.md. Entries
    with no ``ID``, and tags that are not categories (``<MetadataFields>``),
    are skipped rather than trusted.
    """
    return {registration_id: entry.tag
            for registration_id, entry in _model_entries(root)
            if entry.tag in NODE_CATEGORIES}


# --------------------------------------------------------------------------- #
# Blackboard bindings: which keys each node reads and writes, on which board
# --------------------------------------------------------------------------- #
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

# A port with no model entry (a robot without <TreeNodesModel>): it may do
# either.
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
    """Return ``{registration name: {port: (direction, type)}}`` from
    ``<TreeNodesModel>`` (the ``input_port``/``output_port``/``inout_port``
    children that ``addNodeModelToXML`` writes): the direction ``"in"``,
    ``"out"`` or ``"inout"``, and the declared ``type`` as BT.CPP demangled
    it, or None. The type is for display only: its spelling varies by
    compiler, and an enum shows under its C++ name."""
    models = {}
    for registration_id, entry in _model_entries(root):
        ports = models.setdefault(registration_id, {})
        for port in entry:
            if port.tag in PORT_DIRECTIONS and port.get("name"):
                ports[port.get("name")] = (PORT_DIRECTIONS[port.tag], port.get("type") or None)
    return models


def script_references(code):
    """Best-effort ``[(key, dir, start, end)]`` a script reads and writes, in
    order, with each name's offsets in ``code``.

    A name before ``:=`` or ``=`` is written; before ``+=`` and friends it is
    read and written; any other name is read. ``==`` compares. Strings,
    numbers, ``true``/``false`` and ALL_CAPS names (BT.CPP's convention for
    registered scripting enums, which shadow keys: operators.hpp :: ExprName)
    are not keys. No grammar: a malformed script still yields its names.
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
    """``(start, end)`` of ``value`` without its outer ``chars`` (whitespace)."""
    return len(value) - len(value.lstrip(chars)), len(value.rstrip(chars))


def _merge_direction(a, b):
    return a if a == b else "inout"


def _merge_into(directions, key, direction):
    """Record ``direction`` for ``key``, merged with any direction already there."""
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
        """``(board, key)`` of the entry ``key`` reaches from this board,
        following Blackboard::getEntry."""
        scope, key = self.landing(key)
        return scope.board, key

    def landing(self, key):
        """``(scope, key)`` of the entry ``key`` reaches from this board."""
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
        """Whether an entry for ``key`` that lands on this board says the
        board is not autoremapped: on a subtree's board, and neither a
        literal nor a private key, which stay there either way."""
        return self.parent is not None and key not in self.literals and not key.startswith("_")


class _Bindings:
    """Accumulates one node's bindings, one per (port, board, key), with the
    directions of repeated references merged (``x := x + 1`` is inout) and
    the spans of the port's value that name the key."""

    def __init__(self):
        self.by_ref = {}
        self.spans = {}
        self.types = {}                 # a model port's declared type, by ref

    def add(self, port, direction, board_key, span, port_type=None):
        ref = (port, *board_key)
        _merge_into(self.by_ref, ref, direction)
        self.spans.setdefault(ref, set()).add(span)
        if port_type:
            self.types[ref] = port_type

    def merge_boards_into(self, directions):
        """Merge these bindings' directions into ``{(board, key): dir}``."""
        for (_port, board, key), direction in self.by_ref.items():
            _merge_into(directions, (board, key), direction)

    def as_list(self):
        """The bindings as the layout sends them; ``type`` only for a model port's."""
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
    """Return one instance element's category, most authoritative source first:
    a tag that is itself a category (the explicit ``<Action ID="OpenDoor"/>``
    spelling), then the robot's ``<TreeNodesModel>`` (``node_categories``),
    then the nodes BehaviorTree.CPP registers on itself, else ``Undefined``.

    Never guessed from the tree's shape — see docs/protocol.md.
    """
    tag = element.tag
    if tag in NODE_CATEGORIES:
        return tag
    return (node_categories.get(tag)
            or BUILTIN_CATEGORIES.get(tag)
            or CATEGORY_UNDEFINED)


def extract_blackboard_names(root):
    """Return the blackboard names to ask the robot for, in tree order (the
    order BT.CPP writes the blocks in: creation order, depth first).

    Every subtree instance owns a blackboard, and the publisher registers it
    under the subtree's *instance path*, or its tree ID when that is empty
    (groot2_publisher.cpp, constructor) — which BehaviorTree.CPP stamps as
    ``_fullpath`` on each ``<BehaviorTree>`` block. The root subtree's path
    is empty, and older robots omit ``_fullpath`` altogether, hence the
    ``ID`` fallback; duplicates are dropped. The ``<SubTree>`` element's
    own ``_fullpath`` is the *node's* path, which differs when the name
    equals the ID (``Work::2`` for the instance ``Work``), so it isn't read.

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
    """One unrolling of one tree: the ``<BehaviorTree>`` blocks to stitch in,
    the node categories and port models, the subtree boards known to be
    autoremapped, and the node counter behind the ids. What it learns on the
    way: the boards it treated as autoremapped, and the keys BT.CPP creates
    an entry for on each subtree's own board as it builds the tree."""

    def __init__(self, blocks, node_categories, port_models, generation,
                 autoremapped=frozenset()):
        self.blocks = blocks                            # _Blocks: the <BehaviorTree> roots
        self.node_categories = node_categories          # registration name -> category
        self.port_models = port_models                  # registration name -> {port: (dir, type)}
        self.generation = generation                    # prefixes node ids
        self.inferred = autoremapped                    # boards autoremapped, from a dump
        self.node_seq = 0                               # per-tree node counter (uid may be null)
        self.autoremapped = set()                       # boards treated as autoremapped
        self.created = {}                               # subtree board -> {key}: entries made there

    def _next_id(self):
        """A node id unique across handshakes, not just within one tree.

        ``node_seq`` restarts at 1 per tree (it doubles as the unrolled node
        count), so the generation prefix is what keeps two trees' id sets
        disjoint for the dashboard's keyed join — see docs/architecture.md.
        """
        self.node_seq += 1
        return f"{self.generation}:{self.node_seq}"

    def _bindings(self, registration_id, ports, scope, bindings):
        """Add a (non-SubTree) node's port bindings, resolved from ``scope``."""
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
        as it builds the tree (xml_parsing.cpp :: createNodeFromXML ->
        Blackboard::createEntry), noted in ``created`` when it lands on a
        subtree's own board. Hooks are not ports and create nothing."""
        landed, key = scope.landing(key)
        if port not in SCRIPT_HOOKS and landed.created_here(key):
            self.created.setdefault(landed.board, set()).add(key)
        return landed.board, key

    def unroll_node(self, element, scope, beneath, expanding=frozenset()):
        """Recursively convert a layout element into a nested dict.

        ``<SubTree>`` references are stitched in place (``_unroll_subtree``).
        ``expanding`` guards against cyclic subtree references. ``scope`` is
        the blackboard the element's ports are read against. ``beneath``
        collects ``{(board, key): dir}`` merged over this node's bindings and
        all its descendants'.
        """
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
        """A ``<SubTree ID="X">`` reference, stitched in place: the SubTree
        node keeps its own UID and gains the matching ``<BehaviorTree>``
        definition as its child, so *every* UID — the reference and all inner
        nodes — maps cleanly onto incoming status packets. The inner nodes
        read their ports against the subtree instance's own board."""
        ports = extract_ports(element)
        bindings = _Bindings()
        subtree_id = element.get("ID")
        # The board is the instance's path, the block's _fullpath: the
        # publisher names the board by it. It differs from the reference's
        # own _fullpath when the name equals the ID ("Work" vs "Work::2").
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
            # This instance's blackboard, named exactly as
            # extract_blackboard_names asks the robot for it — the dashboard
            # pairs each board with the node that owns it.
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
        it up: ``{=}`` is ``{port}``; ``_autoremap`` is a bool; a ``{key}``
        value remaps to the parent's key, anything else is a literal stored on
        the subtree's own board. Hooks and other non-port names (IsAllowedPortName) are skipped.
        FULLTREE never carries ``_autoremap``, so a board in ``inferred`` is
        autoremapped too, see docs/architecture.md."""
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
    """The ``<BehaviorTree>`` blocks of a FULLTREE, by ID and by ``_fullpath``.

    FULLTREE writes one block per subtree *instance* (``addTreeToXML`` in
    BT.CPP's ``src/xml_parsing.cpp``): a subtree used twice is two blocks with
    the same ID, a different ``_fullpath`` and their own uids.
    """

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
        # block _fullpath -> root element. A path two blocks share (BT.CPP
        # before 4.8.4 let two instances share a name) settles nothing.
        self.by_path = {path: (path, element) for path, element in entries
                        if path and uses[path] == 1}

    def first(self, tree_id):
        """``(_fullpath, root element)`` of ``tree_id``'s first block."""
        return self.by_id.get(tree_id, [(None, None)])[0]

    def instance(self, tree_id, path):
        """``(_fullpath, root element)`` of the block a ``<SubTree
        ID=tree_id _fullpath=path>`` reference expands, ``(None, None)`` for none.

        Its own ``_fullpath`` first. Without one (hand-written XML), or when it
        names no one block (a ``name`` equal to the ID, or shared before
        BT.CPP 4.8.4), the n-th reference of an ID takes the n-th block of
        that ID: BT.CPP lists them in creation order, depth first, the order
        klein unrolls in. A lone definition serves every reference.
        """
        nth = self.taken.get(tree_id, 0)
        self.taken[tree_id] = nth + 1
        if path in self.by_path:
            return self.by_path[path]
        same_id = self.by_id.get(tree_id)
        return same_id[min(nth, len(same_id) - 1)] if same_id else (None, None)


def unroll_tree(root, node_categories, generation, autoremapped=frozenset()):
    """Build the unrolled tree structure from a parsed FULLTREE ``root``.

    ``node_categories`` is ``parse_node_categories(root)``; ``generation``
    prefixes every node id; the subtree boards in ``autoremapped`` are
    autoremapped. Returns ``(tree, unroller)``, the ``_Unroller`` holding
    what it learned (``node_seq``, ``autoremapped``, ``created``). Raises
    ``ValueError`` when the XML has no usable ``<BehaviorTree>`` block.
    """
    blocks = _Blocks(root)
    first_tree_id = next(iter(blocks.by_id), None)

    # Prefer an explicit entrypoint if the XML declares one; otherwise the
    # first <BehaviorTree> block is the main tree.
    main_tree_id = root.get("main_tree_to_execute") or first_tree_id
    if main_tree_id not in blocks.by_id:
        main_tree_id = first_tree_id
    main_path, main_root = blocks.first(main_tree_id)

    if main_root is None:
        raise ValueError("layout XML contains no usable <BehaviorTree> block")

    # The root's own blackboard, taken from *its* block rather than the first
    # one — main_tree_to_execute need not point at the first <BehaviorTree>.
    # Real robots leave the root's _fullpath empty, so this falls through to
    # the tree ID, exactly as extract_blackboard_names does.
    root_board = main_path or main_tree_id
    unroller = _Unroller(blocks, node_categories, parse_port_models(root), generation,
                         autoremapped)
    tree = unroller.unroll_node(main_root, _Scope(root_board), {})
    tree["root_tree_id"] = main_tree_id
    tree["board"] = root_board
    return tree, unroller


# --------------------------------------------------------------------------- #
# The parsed tree, as the gateway keeps it
# --------------------------------------------------------------------------- #
@dataclasses.dataclass(frozen=True, eq=False)
class TreeLayout:
    """One parsed FULLTREE XML: what the gateway keeps until a handshake
    brings a different XML, and what each recording segment carries.
    Segments recorded while the XML is unchanged share one, which is what
    groups them into one tree run (compared by identity)."""
    generation: int             # the handshake's number; prefixes every node id
    xml: str                    # the FULLTREE XML, to spot an unchanged tree
    tree: dict                  # the unrolled tree, as sent to dashboards
    uids: list                  # every node uid, sorted
    node_count: int             # nodes unrolled, uid or not
    categories: dict            # registration name -> category, from <TreeNodesModel>
    blackboard_names: list      # subtree instance paths to ask for, in tree order
    autoremapped: frozenset = frozenset()   # subtree boards whose keys go to the parent

    @property
    def size(self):
        """The state's length: max uid + 1."""
        return self.uids[-1] + 1 if self.uids else 1

    @property
    def blackboard_request(self):
        """The BLACKBOARD request's argument frame, ``b"name1;name2"``."""
        return ";".join(self.blackboard_names).encode("utf-8")


def parse_layout(xml, generation, boards=None):
    """The ``TreeLayout`` of a FULLTREE reply's ``xml``; ``generation``
    prefixes every node id, so two handshakes' trees never share one.

    ``boards``, the robot's first blackboard dump ``{board: keys}``, tells
    which subtrees are autoremapped, which the XML can't (see
    ``infer_autoremap``). The ids don't depend on it.

    Raises ``ET.ParseError`` (not XML) or ``ValueError`` (no usable
    ``<BehaviorTree>`` block).
    """
    root = ET.fromstring(xml)
    # Built before unrolling, because unroll_tree stamps each node's category
    # from it.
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

    BT.CPP creates an entry for every ``{key}`` port while it builds the
    tree, and the publisher's dump lists every entry, written or not. So a
    board the dump holds, on which ``created`` (``{board: keys}``, from one
    unrolling) says entries were made, but which holds none of them, sent
    them on: its subtree is autoremapped (``Blackboard::createEntryImpl``).
    A board the dump lacks says nothing. Each unrolling with the boards found
    so far reveals the next level up, so ``parse_layout`` repeats it until
    no new board turns up.

    The limit: a subtree whose every such key was removed (UnsetBlackboard)
    before the dump reads as autoremapped.
    """
    return frozenset(board for board, keys in created.items()
                     if board in boards and not keys & set(boards[board]))
