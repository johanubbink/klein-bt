// replay.js — a recorded stream of klein's frames, played back as a source of
// frames in place of the WebSocket (the demo, scripts/make_demo.py). At the
// stream's end it starts over as a restarted klein would: opened() again and
// a `rec` frame naming a new session, so the dashboard drops the old copy.

const MAGIC = "klein-stream 1\n";
const TICK_MS = 50;

// The file as klein/streaming.py's encode_stream writes it, as [{t, data}]:
// t in ms since the dashboard connected. Throws on a file that isn't a
// stream, or is cut short.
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

// The index past the last frame due by `t` ms.
function due(frames, from, t) {
    let i = from;
    while (i < frames.length && frames[i].t <= t) i++;
    return i;
}

// A text frame as lap `lap` hands it: from the second lap on, a `rec` frame
// names a session of its own, so the dashboard drops the last lap's copy.
function lapped(data, lap) {
    return lap && data.type === "rec" ? { ...data, session: `${data.session}:${lap}` } : data;
}

// Loops; a stream that ends when it starts (a backfill alone) plays once.
// A file that can't be fetched or read plays nothing: the page keeps waiting.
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
        else sink.message(lapped(data, lap));
    }
    begin();
    setInterval(tick, TICK_MS);
}

export { parse, due, lapped, play };
