// frames.js — the latest frames, for when there is no recording to show
// (--record-buffer 0, or a robot older than BehaviorTree.CPP 4.3.3): the
// `layout` and `status` frames' data, the blackboard (a snapshot, then each
// changes frame applied; null before this tree's snapshot) and its changes
// over the last KleinRecording.BB_RECENT, timed by the gateway (`t`): the
// blackboard panel's track. app.js hands it each JSON frame (take) and
// empties it when klein re-sends everything (clear); KleinView.frame and
// the blackboard panel read it (frames, track).
// No DOM. See docs/architecture.md, "Rendering".

import * as R from "./recording.js";

const track = R.createTrack();
const frames = { tree: null, status: {}, boards: null, track };

// A layout frame: a new tree, whose status and boards are still to come
// (its uids indexed the previous tree).
function takeLayout({ data }) {
    if (!data) return null;
    Object.assign(frames, { tree: data, status: {}, boards: null });
    return { boards: true };
}

function takeStatus({ data }) {
    frames.status = data;
    return { boards: false };
}

// The live blackboard: a full snapshot (on connect, and first for each tree)...
function takeBoards({ t, data }) {
    frames.boards = data || {};
    track.addBoards(t, frames.boards);
    track.evictBefore(t - R.BB_RECENT);
    return { boards: true };
}

// ...then only what a poll changed. Changes before this tree's snapshot have
// nothing to apply to (it is on its way, and holds them): ignored. An empty
// frame still moves the panel's time: a render repaints it only if its
// marks may have aged out.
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

// Keep what `message` carries. Returns what a render must repaint,
// {boards}: whether the boards shown may have changed; or null with
// nothing to show (a frame of another kind, or nothing to apply).
function take(message) {
    return TAKE[message.type]?.(message) ?? null;
}

// klein re-sends everything (a WebSocket opened).
function clear() {
    Object.assign(frames, { tree: null, status: {}, boards: null });
    track.clear();
}

export { frames, track, take, clear };
