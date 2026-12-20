"""The keys (``keys.js``): ``chord``, ``resolve`` and the key sheet, a table
written out by hand from docs/ui-rules.md, "Keyboard".
"""
from tests.make_vectors.scenarios import STATIC


def _chord_cases():
    """``chord``: the press a key table row names, from ``event.key`` and its
    modifiers. A symbol counts as typed, whatever Shift or AltGr (Ctrl+Alt
    on Windows) the layout needs for it; Ctrl/Cmd and Alt otherwise leave
    the press to the browser; on a letter or a named key Shift is its own."""
    table = [
        ("a letter, lower case", {"key": "r"}, "r"),
        ("caps lock: the same letter", {"key": "R"}, "r"),
        ("Shift+letter is its own", {"key": "R", "shift": True}, "Shift+r"),
        ("Shift+arrow is its own", {"key": "ArrowLeft", "shift": True}, "Shift+ArrowLeft"),
        ("Space is a named key", {"key": " "}, " "),
        ("Shift+Space is its own", {"key": " ", "shift": True}, "Shift+ "),
        ("AltGr \\ is \\", {"key": "\\", "altGraph": True}, "\\"),
        ("Ctrl+Alt \\ (AltGr on Windows) is \\", {"key": "\\", "ctrl": True, "alt": True}, "\\"),
        ("Shift ? is ?", {"key": "?", "shift": True}, "?"),
        ("Ctrl+\\ is the browser's", {"key": "\\", "ctrl": True}, None),
        ("Alt+\\ is the browser's", {"key": "\\", "alt": True}, None),
        ("Cmd+\\ is the browser's", {"key": "\\", "meta": True}, None),
        ("Ctrl+Alt+letter is not AltGr", {"key": "r", "ctrl": True, "alt": True}, None),
        ("Ctrl+R is the browser's", {"key": "r", "ctrl": True}, None),
        ("Cmd+R is the browser's", {"key": "r", "meta": True}, None),
        ("Alt+← is the browser's Back", {"key": "ArrowLeft", "alt": True}, None),
        ("Ctrl+F is search's", {"key": "f", "ctrl": True}, "Ctrl+f"),
        ("Cmd+F too", {"key": "f", "meta": True}, "Ctrl+f"),
        ("Ctrl+Shift+F is the browser's", {"key": "F", "ctrl": True, "shift": True}, None),
        ("Ctrl+Alt+F is the browser's", {"key": "f", "ctrl": True, "alt": True}, None),
        ("Ctrl+Z is undo's", {"key": "z", "ctrl": True}, "Ctrl+z"),
        ("Cmd+Z too", {"key": "z", "meta": True}, "Ctrl+z"),
        ("Shift+Ctrl+Z is redo's", {"key": "Z", "ctrl": True, "shift": True}, "Shift+Ctrl+z"),
        ("Shift+Cmd+Z too", {"key": "Z", "meta": True, "shift": True}, "Shift+Ctrl+z"),
        ("Ctrl+Y is redo's too", {"key": "y", "ctrl": True}, "Ctrl+y"),
        ("Cmd+Y is the browser's (History)", {"key": "y", "meta": True}, None),
        ("Ctrl+Alt+Z is the browser's", {"key": "z", "ctrl": True, "alt": True}, None),
        ("no key", {"key": ""}, None),
    ]
    return [{"name": f"chord: {what}", "call": "KleinKeys.chord", "args": [_press(press)],
             "expect": want} for what, press, want in table]


def _press(press):
    return {"shift": False, "ctrl": False, "meta": False, "alt": False, "altGraph": False,
            **press}


def _resolve_cases():
    """``resolve``: the action a press names (docs/ui-rules.md, "Keyboard"),
    or null for a key with nothing bound, a press the browser keeps, or the
    focus keeping it (``ctx.focus``: a text field keeps every key, the
    search field every key but Esc and its own, which name its actions, a
    choice its arrows and Space, a button its Space)."""
    bound = [("ArrowLeft", "stepBack"), ("ArrowUp", "stepBack"), ("ArrowRight", "stepForward"),
             ("ArrowDown", "stepForward"), (" ", "playPause"), ("Home", "oldest"),
             ("End", "live"), ("Escape", "back"), ("f", "followAction"), ("r", "fit"),
             ("v", "whatRan"), ("s", "solo"), ("h", "hide"), ("[", "previousChange"),
             ("]", "nextChange"), ("1", "treeView"), ("2", "timelineView"), ("?", "keySheet"), ("/", "search"),
             ("n", "nextMatch")]
    table = [(f"{key!r} is {action}", {"key": key}, None, action) for key, action in bound]
    in_field = [("Enter", False, "commitNext"), ("Enter", True, "commitPrevious"),
                ("ArrowDown", False, "previewNext"), ("ArrowUp", False, "previewPrevious"),
                ("Escape", False, "back"), ("Shift+ArrowUp", True, None), ("/", False, None),
                ("n", False, None), ("r", False, None), ("ArrowLeft", False, None),
                ("?", True, None), ("1", False, None)]
    table += [(f"the search field: {'Shift+' if shift else ''}{key!r} is {action}",
               {"key": key.removeprefix("Shift+"), "shift": shift}, "search", action)
              for key, shift, action in in_field]
    table += [
        ("AltGr [ is the previous change", {"key": "[", "altGraph": True}, None, "previousChange"),
        ("Ctrl+Alt ] (AltGr on Windows) is the next change",
         {"key": "]", "ctrl": True, "alt": True}, None, "nextChange"),
        ("Ctrl+] is the browser's", {"key": "]", "ctrl": True}, None, None),
        ("caps lock R fits", {"key": "R"}, None, "fit"),
        ("\\ is merged into R", {"key": "\\"}, None, None),
        ("AltGr \\ too", {"key": "\\", "altGraph": True}, None, None),
        ("Ctrl+R reloads the page", {"key": "r", "ctrl": True}, None, None),
        ("Ctrl+F is search", {"key": "f", "ctrl": True}, None, "search"),
        ("Ctrl+F again in the field is the browser's", {"key": "f", "ctrl": True}, "search", None),
        ("Ctrl+Z is undo", {"key": "z", "ctrl": True}, None, "undo"),
        ("Shift+Ctrl+Z is redo", {"key": "Z", "ctrl": True, "shift": True}, None, "redo"),
        ("Ctrl+Y is redo", {"key": "y", "ctrl": True}, None, "redo"),
        ("a focused button lets Ctrl+Z through", {"key": "z", "ctrl": True}, "button", "undo"),
        ("the search field keeps Ctrl+Z: its own undo",
         {"key": "z", "ctrl": True}, "search", None),
        ("a text field keeps Shift+Ctrl+Z", {"key": "Z", "ctrl": True, "shift": True}, "text",
         None),
        ("Z alone is unbound", {"key": "z"}, None, None),
        ("a text field keeps Ctrl+F", {"key": "f", "ctrl": True}, "text", None),
        ("Shift+N is the previous match", {"key": "N", "shift": True}, None, "previousMatch"),
        ("Enter is unbound outside the search field", {"key": "Enter"}, None, None),
        ("a text field keeps Enter", {"key": "Enter"}, "text", None),
        ("Shift+← is the previous failure", {"key": "ArrowLeft", "shift": True}, None,
         "previousFailure"),
        ("Shift+→ is the next failure", {"key": "ArrowRight", "shift": True}, None, "nextFailure"),
        ("Shift+↑ is unbound", {"key": "ArrowUp", "shift": True}, None, None),
        ("a text field keeps Shift+←", {"key": "ArrowLeft", "shift": True}, "text", None),
        ("Shift+R is unbound", {"key": "R", "shift": True}, None, None),
        ("T is unbound (the theme is a setting)", {"key": "t"}, None, None),
        ("Shift ? is the key sheet", {"key": "?", "shift": True}, None, "keySheet"),
        ("Shift 2 on a layout that types 2 with it", {"key": "2", "shift": True}, None,
         "timelineView"),
        ("a choice lets 2 through", {"key": "2"}, "choice", "timelineView"),
        ("a text field keeps ?", {"key": "?", "shift": True}, "text", None),
        ("a focused button keeps Space", {"key": " "}, "button", None),
        ("a focused button lets ← through", {"key": "ArrowLeft"}, "button", "stepBack"),
        ("a focused button lets R through", {"key": "r"}, "button", "fit"),
        ("a focused button lets Esc through", {"key": "Escape"}, "button", "back"),
        ("a choice keeps its arrows", {"key": "ArrowDown"}, "choice", None),
        ("a choice keeps Space", {"key": " "}, "choice", None),
        ("a choice lets R through", {"key": "r"}, "choice", "fit"),
        ("a text field keeps R", {"key": "r"}, "text", None),
        ("a text field keeps ←", {"key": "ArrowLeft"}, "text", None),
        ("a text field keeps Esc", {"key": "Escape"}, "text", None),
    ]
    return [{"name": f"resolve: {what}", "call": "KleinKeys.resolve",
             "args": [_press(press), {"focus": focus}], "expect": want}
            for what, press, focus, want in table]


def _sheet_cases():
    """``sheet``: the ``?`` sheet, every key of the table and nothing else,
    under its group (docs/ui-rules.md §6), a row per label with the keys
    that share it as their chips (``keyName``)."""
    names = [("ArrowLeft", "←"), ("ArrowDown", "↓"), (" ", "Space"), ("Escape", "Esc"),
             ("Home", "Home"), ("f", "F"), ("?", "?"), ("[", "["), ("1", "1"),
             ("Shift+ArrowRight", "Shift+→"), ("Ctrl+f", "Ctrl+F"), ("Shift+Enter", "Shift+Enter"),
             ("Shift+Ctrl+z", "Shift+Ctrl+Z")]
    rows = {
        "Time": [(["←", "→", "↑", "↓"], "Transition"), (["Shift+←", "Shift+→"], "Failure"),
                 (["[", "]"], "Change"),
                 (["Space"], "Play, pause"), (["Home"], "Oldest"), (["End"], "Live"),
                 (["Esc"], "Close, clear, live")],
        "Tree": [(["F"], "Follow"), (["R"], "Show all"), (["V"], "What ran"),
                 (["S"], "Solo"), (["H"], "Hide"), (["Ctrl+Z"], "Undo"), (["Shift+Ctrl+Z", "Ctrl+Y"], "Redo"),
                 (["1"], "Tree"), (["2"], "Timeline"), (["B"], "Blackboard"), (["?"], "Keys")],
        "Search": [(["/", "Ctrl+F"], "Search"), (["Enter"], "Next match"),
                   (["Shift+Enter"], "Previous match"), (["↑", "↓"], "Preview"),
                   (["N", "Shift+N"], "Next, previous")],
    }
    sheet = [{"group": group, "rows": [{"keys": keys, "label": label} for keys, label in table]}
             for group, table in rows.items()]
    return ([{"name": f"keyName: {press!r} is {name}", "call": "KleinKeys.keyName",
              "args": [press], "expect": name} for press, name in names]
            + [{"name": "sheet: every key once, by group and label", "call": "KleinKeys.sheet",
                "args": [], "expect": sheet}])


def key_vectors():
    """The key table: ``chord``, ``resolve`` and the ``?`` sheet, behaviour
    by behaviour."""
    return {"modules": {"KleinKeys": str(STATIC / "keys.js")},
            "cases": _chord_cases() + _resolve_cases() + _sheet_cases()}
