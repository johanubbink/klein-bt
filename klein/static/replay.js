// replay.js — a recorded stream of klein's frames, played back as a source of
// frames in place of the WebSocket (connection.js picks one; the demo's page
// names the stream, scripts/make_demo.py). play() fetches the file, then
// hands the sink each frame at its recorded time, as a connection does:
// opened() first, then message(json) and records(buffer). At the stream's
// end it starts over as a restarted klein would: opened() again, and the
// `rec` frame naming a new session, so the dashboard drops the old copy and
// its cursor goes live. parse (the file, as klein/streaming.py's
// encode_stream writes it) and due (the frames whose time has come) are
// pure: no DOM, no timer.
// See docs/architecture.md, "Browser side: one port".

const MAGIC = "klein-stream 1\n";
const TICK_MS = 50;             // how often the frames due are handed over

// A stream file's frames in order, [{t, data}]: t in ms since the dashboard
// connected, data a text frame's JSON parsed or a binary frame's
// ArrayBuffer. Throws on a file that isn't a stream, or is cut short.
function parse(buffer) {
    const bytes = new Uint8Array(buffer);
    const view = new DataView(buffer);
    const text = new TextDecoder();
    if (text.decode(bytes.subarray(0, MAGIC.length)) !== MAGIC) throw new Error("not a klein stream");
    const frames = [];
    let at = MAGIC.length;
    while (at < bytes.length) {
        const t = view.getUint32(at, true), binary = view.getUint8(at + 4) === 1;
        const start = at + 9, end = start + view.getUint32(at + 5, true);
        if (end > bytes.length) throw new Error("klein stream cut short");
        frames.push({ t, data: binary ? buffer.slice(start, end)
            : JSON.parse(text.decode(bytes.subarray(start, end))) });
        at = end;
    }
    return frames;
}

// The index past the last of `frames` due by `t` ms, from index `from` on.
function due(frames, from, t) {
    let i = from;
    while (i < frames.length && frames[i].t <= t) i++;
    return i;
}

// Play the stream at `url` into `sink` ({opened(), records(buffer),
// message(json)}), looping; a stream that ends when it starts (a backfill
// alone) plays once. A file that can't be fetched or read plays nothing:
// the page keeps waiting.
async function play(url, sink) {
    const file = await (await fetch(url)).arrayBuffer();
    let frames = parse(file);
    const length = frames.length ? frames.at(-1).t : 0;
    let lap = 0, next = 0, start = 0;
    function begin() {
        start = performance.now();
        next = 0;
        sink.opened();
        tick();                 // the backfill in the same task: no empty frame
    }
    function tick() {
        const end = due(frames, next, performance.now() - start);
        for (; next < end; next++) hand(frames[next].data);
        if (next === frames.length && length > 0) {
            lap++;
            frames = parse(file);       // a lap shares no frame with the last one
            begin();
        }
    }
    function hand(data) {
        if (data instanceof ArrayBuffer) sink.records(data);
        else if (lap && data.type === "rec") sink.message({ ...data, session: `${data.session}:${lap}` });
        else sink.message(data);
    }
    begin();
    setInterval(tick, TICK_MS);
}

export { parse, due, play };
