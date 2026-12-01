// search.js — what a query finds: klein's own fuzzy matcher (fuzzy), the
// query's words and its one prefix (parse), the Tree view's ranked results,
// nodes then keys (searchAll), and the Timeline view's filter on node and
// subtree names (nameFilter). The search field (find.js) shows them; the
// Timeline's rows and the Log's (recording.js) filter with nameFilter, so
// one query means one thing in both views.
// Pure: no DOM.
// See docs/architecture.md, "Search", and docs/ui-rules.md §6.

// A match is a subsequence of the text (fzy's model, no library): each
// matched character earns a bonus at the text's start, after a separator
// or on a camelCase hump, a run of consecutive ones earns more, and a gap
// costs a little, as does a late start. Smart case: a query with an upper
// case letter matches case for case, else case is ignored. A match scoring
// below CUTOFF per typed character is no match (junk such as "suc" in
// "Sequence"); a text equal to the query scores 2 per character.
const SEPARATOR = /[\s_\-:/{}=.>]/;
const NONE = -1e9;
const GAP = -0.02;
const LEAD = -0.005;
const RUN = 1.0;
const CUTOFF = 0.3;
// A node found by its type (registration ID) rather than its name ranks
// below the same match on a name, and underlines nothing.
const TYPE_WEIGHT = 0.85;

// The bonus for matching text[j]: at the start, after a separator, on a
// lower-to-upper hump.
function bonusAt(text, j) {
    if (j === 0) return 0.9;
    const p = text[j - 1], c = text[j];
    if (SEPARATOR.test(p)) return 0.8;
    if (p === p.toLowerCase() && c !== c.toLowerCase()) return 0.7;
    return 0;
}

// Whether every character of q occurs in s, in order.
function isSubsequence(q, s) {
    let k = 0;
    for (let j = 0; j < s.length && k < q.length; j++) if (s[j] === q[k]) k++;
    return k === q.length;
}

// fzy's two tables: d[i][j], the best score with q[i] matched at s[j];
// m[i][j], the best with q[..i] matched somewhere in s[..j].
function tables(q, s, text) {
    const d = [], m = [];
    for (let i = 0; i < q.length; i++) {
        d.push(new Float64Array(s.length).fill(NONE));
        m.push(new Float64Array(s.length).fill(NONE));
        let best = NONE;
        for (let j = i; j < s.length; j++) {
            if (s[j] === q[i]) {
                d[i][j] = i === 0 ? j * LEAD + bonusAt(text, j)
                    : Math.max(m[i - 1][j - 1] + bonusAt(text, j), d[i - 1][j - 1] + RUN);
            }
            m[i][j] = best = Math.max(d[i][j], best + GAP);
        }
    }
    return { d, m };
}

// The matched positions of the best score, walked back from the end; a
// character matched as part of a run pulls in the one before it.
function backtrack({ d, m }, n, len) {
    const pos = new Array(n);
    let must = false;
    for (let i = n - 1, j = len - 1; j >= 0 && i >= 0; j--) {
        if (d[i][j] > NONE / 2 && (must || d[i][j] === m[i][j])) {
            must = i > 0 && j > 0 && d[i][j] === d[i - 1][j - 1] + RUN;
            pos[i--] = j;
        }
    }
    return pos;
}

// One term against a text: {score, pos} (pos: the matched indices into
// text, ascending), or null for no match.
function fuzzy(query, text) {
    const n = query.length;
    if (!n || n > text.length) return null;
    const s = query === query.toLowerCase() ? lower(text) : text;
    if (!isSubsequence(query, s)) return null;
    if (s === query) return { score: 2 * n, pos: [...query].map((c, i) => i) };
    const t = tables(query, s, text);
    const score = t.m[n - 1][s.length - 1];
    return score < CUTOFF * n ? null : { score, pos: backtrack(t, n, s.length) };
}

// text in lower case, one UTF-16 unit for one, so positions stay the
// text's (a unit whose lower case is longer stays as it is).
function lower(text) {
    const s = text.toLowerCase();
    if (s.length === text.length) return s;
    return Array.from({ length: text.length }, (_, i) => {
        const c = text[i].toLowerCase();
        return c.length === 1 ? c : text[i];
    }).join("");
}

// A query's words: its terms, each matched on its own, and the status of
// its one prefix, is:<status> (any case, a status's first letters:
// "is:fail"), or null.
function parse(query) {
    const terms = [];
    let status = null;
    for (const word of (query || "").trim().split(/\s+/)) {
        const prefix = /^is:(.*)$/i.exec(word);
        if (prefix) status = prefix[1] ? prefix[1].toUpperCase() : status;
        else if (word) terms.push(word);
    }
    return { terms, status };
}

// Every term against a text: the scores summed and the positions merged,
// or null when a term misses.
function matchTerms(terms, text) {
    let score = 0;
    const pos = new Set();
    for (const term of terms) {
        const found = fuzzy(term, text);
        if (!found) return null;
        score += found.score;
        found.pos.forEach((p) => pos.add(p));
    }
    return { score, pos: [...pos].sort((a, b) => a - b) };
}

// A node against the terms: by its name, else (scaled down, nothing
// underlined) by its type.
function matchNode(terms, node) {
    if (!terms.length) return { score: 0, pos: [] };
    const found = matchTerms(terms, node.name);
    if (found || !node.type || node.type === node.name) return found;
    const byType = matchTerms(terms, node.type);
    return byType && { score: byType.score * TYPE_WEIGHT, pos: [] };
}

// Whether a node's status at the cursor ({status, from}: "was X" counts as
// X) starts with the prefix's.
function hasStatus(entry, status) {
    const now = entry?.status || "IDLE";
    return now.startsWith(status) || Boolean(entry?.from?.startsWith(status));
}

// The Tree view's results for a query: {nodes, keys, total}. nodes, of
// [{uid, name, type}] in tree order, ranked by score (ties in tree order),
// each {uid, score, pos}; keys, of [{board, key}], ranked the same way,
// each {board, key, score, pos} (none with a status prefix: a key has no
// status). state, {uid: {status, from}}, is what the cursor shows. An
// empty query finds nothing.
function searchAll(nodes, keys, query, state = {}) {
    const { terms, status } = parse(query);
    const out = { nodes: [], keys: [], total: 0 };
    if (!terms.length && !status) return out;
    nodes.forEach((node, order) => {
        if (status && !hasStatus(state[node.uid], status)) return;
        const found = matchNode(terms, node);
        if (found) out.nodes.push({ uid: node.uid, score: found.score, pos: found.pos, order });
    });
    if (!status) {
        keys.forEach((k, order) => {
            const found = matchTerms(terms, k.key);
            if (found) out.keys.push({ board: k.board, key: k.key, ...found, order });
        });
    }
    const rank = (a, b) => b.score - a.score || a.order - b.order;
    for (const list of [out.nodes, out.keys]) {
        list.sort(rank);
        list.forEach((item) => delete item.order);
    }
    out.total = out.nodes.length + out.keys.length;
    return out;
}

// The Timeline view's filter for a query: (name, subtree) => whether a
// node whose name, or whose subtree's name, matches every term is kept;
// null when the query has no term (nothing is filtered). A status prefix
// filters nothing here: a row list that changed with the cursor would move
// under the reader.
function nameFilter(query) {
    const { terms } = parse(query);
    if (!terms.length) return null;
    return (name, subtree) => Boolean(matchTerms(terms, name) || matchTerms(terms, subtree || ""));
}

export { fuzzy, parse, searchAll, nameFilter };
