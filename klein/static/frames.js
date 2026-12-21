// frames.js — the latest frames, for when there is no recording to show
// (--record-buffer 0, or a robot older than BehaviorTree.CPP 4.3.3): the
// layout, status and blackboard frames' data, and the blackboard's changes
// over the last KleinRecording.BB_RECENT (the blackboard panel's track).
// No DOM. See docs/architecture.md, "Rendering".

import * as R from "./recording.js";

const track = R.createTrack();
const frames = { tree: null, status: {}, boards: null, track };

// Its status and boards are still to come (its uids indexed the previous tree).
function takeLayout({ data }) {
    if (!data) return null;
    Object.assign(frames, { tree: data, status: {}, boards: null });
    return { boards: true };
}

function takeStatus({ data }) {
    frames.status = data;
    return { boards: false };
}

// A full snapshot (on connect, and first for each tree)...
function takeBoards({ t, data }) {
    frames.boards = data || {};
    track.addBoards(t, frames.boards);
    track.evictBefore(t - R.BB_RECENT);
    return { boards: true };
}

// ...then only what a poll changed. Changes before this tree's snapshot are
// ignored: the snapshot, on its way, holds them. An empty frame still moves
// the panel's time, so its aged marks can be repainted.
function takeBoardChanges({ t, changes, removed, boards }) {
    if (!frames.boards) return null;
    for (const board of boards) frames.boards[board] ??= {};
    for (const [board, key, value] of changes) frames.boards[board][key] = value;
    for (const [board, key] of removed) delete frames.boards[board]?.[key];
    track.add(t, changes, removed, boards);
    track.evictBefore(t - R.BB_RECENT);
    return { boards: changes.length + removed.length + boards.length > 0 };
}

const TAKE = {
    layout: takeLayout, status: takeStatus, blackboard: takeBoards,
    blackboard_changes: takeBoardChanges,
};

// Returns {boards}: whether the boards shown may have changed; or null with
// nothing to show.
function take(message) {
    return TAKE[message.type]?.(message) ?? null;
}

// A WebSocket opened: klein re-sends everything.
function clear() {
    Object.assign(frames, { tree: null, status: {}, boards: null });
    track.clear();
}

export { frames, track, take, clear };
