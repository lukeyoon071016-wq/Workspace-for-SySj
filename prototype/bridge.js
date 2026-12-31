/* Brown Project v0.1 — local, deterministic, read-only data conversion.
 * Illustrative schemas, NOT vendor integrations. Positions are translation-only.
 * No control connection, inference of unobserved quantities, or executable actions.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.BrownProject = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const VERSION = "0.1.0";
  const MAX_ROWS = 100000;
  const EPS = 0.001;
  const fields = ["toolPositionM", "objectPositionM", "held", "forceN", "outcome"];
  const spec = {
    csv: { description: "Illustrative A: CSV, ms/mm/N, identity frame", timeScale: 0.001, positionScale: 0.001, forceScale: 1, translationM: [0, 0, 0], axes: [1, 2, 3], frame: "fixture-cell" },
    jsonl: { description: "Illustrative B: JSONL, s/cm/mN, rotated + offset frame", timeScale: 1, positionScale: 0.01, forceScale: 0.001, translationM: [0.5, 0, 0], axes: [-2, 1, 3], frame: "fixture-cell" }
  };
  const cols = ["time_ms","tool_x_mm","tool_y_mm","tool_z_mm","object_x_mm","object_y_mm","object_z_mm","held","force_N","outcome"];
  const missing = v => v === null || v === undefined || (typeof v === "string" && v.trim() === "");
  const rounded = n => { const v = Number(n.toPrecision(14)); return Object.is(v, -0) ? 0 : v; };
  function number(v, name) {
    if (missing(v)) return null;
    if (!(typeof v === "number" || (typeof v === "string" && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(v.trim()))) || !Number.isFinite(Number(v))) throw Error("Invalid numeric field: " + name);
    return Number(v);
  }
  function held(v) {
    if (missing(v)) return null;
    if (v === true || v === 1 || v === "1" || v === "true") return true;
    if (v === false || v === 0 || v === "0" || v === "false") return false;
    throw Error("Invalid held observation");
  }
  function outcome(v) {
    if (missing(v)) return null;
    if (!["success", "failure", "intervention"].includes(v)) throw Error("Invalid outcome");
    return v;
  }
  function vector(v, name, cfg) {
    if (missing(v)) return null;
    if (!Array.isArray(v) || v.length !== 3) throw Error("Invalid 3-vector: " + name);
    const parsed = v.map((x, i) => number(x, name + "[" + i + "]"));
    // A partial vector is not a valid measured 3D point. Never fill its missing components.
    if (parsed.some(x => x === null)) return null;
    return cfg.axes.map((axis, i) => rounded(Math.sign(axis) * parsed[Math.abs(axis)-1] * cfg.positionScale + cfg.translationM[i]));
  }
  // RFC-style quotes and separators; embedded newlines are intentionally unsupported.
  function csvLine(line) {
    const out = []; let v = "", quoted = false, ended = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (quoted) {
        if (c === '"') {
          if (line[i+1] === '"') { v += '"'; i++; } else { quoted = false; ended = true; }
        } else v += c;
      } else if (c === ",") { out.push(v); v = ""; ended = false; }
      else if (c === '"' && !v && !ended) quoted = true;
      else if (c === '"' || ended) throw Error("Malformed CSV quote");
      else v += c;
    }
    if (quoted) throw Error("Unterminated CSV quote (multiline fields not supported)");
    out.push(v); return out;
  }
  // After grammar validation, scan intact JSON tokens: revivers only see the
  // final value. Decode keys so that escaped aliases collide in the same object.
  function uniqueKeys(s) {
    const objects = [];
    for (const match of s.matchAll(/"(?:\\.|[^"\\])*"|[{}]/g)) {
      const token = match[0];
      if (token === "{") objects.push(new Set());
      else if (token === "}") objects.pop();
      else {
        let i = match.index + token.length;
        while (i < s.length && /\s/.test(s[i])) i++;
        if (s[i] !== ":") continue;
        const key = JSON.parse(token), keys = objects[objects.length - 1];
        if (keys.has(key)) throw Error("Duplicate JSON key: " + key);
        keys.add(key);
      }
    }
  }
  function parse(text, format) {
    if (typeof text !== "string" || !text.trim()) throw Error("Input is empty");
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).map((s, i) => ({ s, line: i + 1 })).filter(x => x.s.trim());
    if (lines.length > MAX_ROWS + (format === "csv" ? 1 : 0)) throw Error("Prototype row limit exceeded");
    if (format === "csv") {
      const header = csvLine(lines.shift().s);
      if (new Set(header).size !== header.length) throw Error("Duplicate CSV header");
      if (!header.includes("time_ms")) throw Error("Required CSV header: time_ms");
      return lines.map(({s,line}) => {
        try {
          const values = csvLine(s);
          if (values.length !== header.length) throw Error("CSV column count mismatch");
          return {raw: Object.fromEntries(header.map((h,i) => [h,values[i]])), line};
        } catch(e) { throw Error("Source line " + line + ": " + e.message); }
      });
    }
    return lines.map(({s,line}) => {
      try {
        const raw = JSON.parse(s);
        uniqueKeys(s);
        if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw Error("Expected object");
        return {raw,line};
      } catch(e) { throw Error("Source line " + line + ": " + e.message); }
    });
  }
  function normalize(text, format, options = {}) {
    if (!Object.hasOwn(spec, format)) throw Error("Unsupported format; choose csv or jsonl");
    const cfg = spec[format], rows = parse(text, format);
    if (!rows.length) throw Error("No samples");
    const sourceFile = String(options.sourceFile || "input");
    const sourceSha256 = options.sourceSha256 || null;
    if (sourceSha256 !== null && !/^[a-f0-9]{64}$/.test(sourceSha256)) throw Error("Invalid source SHA-256");
    let start = null, last = null;
    const samples = rows.map(({raw:r,line}, i) => {
      try {
        const t = number(format === "csv" ? r.time_ms : r.ts_s, "timestamp");
        if (t === null) throw Error("Missing timestamp");
        // Difference first; avoids subtracting two scaled large clock values.
        if (start === null) start = t;
        if (last !== null && t <= last) throw Error("Timestamps must strictly increase; no sorting/deduplication");
        last = t;
        const timeS = rounded((t - start) * cfg.timeScale);
        if (!Number.isFinite(timeS)) throw Error("Timestamp overflow");
        const tool = format === "csv" ? cols.slice(1,4).map(k => r[k]) : r.tcp_cm;
        const obj = format === "csv" ? cols.slice(4,7).map(k => r[k]) : r.object_cm;
        const f = number(format === "csv" ? r.force_N : r.force_mN, "force magnitude");
        if (f !== null && f < 0) throw Error("Negative force magnitude");
        const sample = {
          index: i, timeS,
          toolPositionM: vector(tool, "tool position", cfg),
          objectPositionM: vector(obj, "object position", cfg),
          held: held(r.held),
          forceN: f === null ? null : rounded(f * cfg.forceScale),
          outcome: outcome(format === "csv" ? r.outcome : r.result),
          provenance: { sourceFile, sourceLine: line, sourceTimestamp: t }
        };
        sample.observed = Object.fromEntries(fields.map(k => [k, sample[k] !== null]));
        return sample;
      } catch(e) { throw Error("Source line " + line + ": " + e.message); }
    });
    for (let i=1;i<samples.length;i++) if (!(samples[i].timeS > samples[i-1].timeS)) throw Error("Timestamps collide after normalization");
    const gaps = [];
    for (let i=1;i<samples.length;i++) if (samples[i].timeS - samples[i-1].timeS > 0.5) gaps.push({ from: i-1, to: i, gapS: rounded(samples[i].timeS-samples[i-1].timeS) });
    const missingCounts = Object.fromEntries(fields.map(k => [k, samples.filter(s => !s.observed[k]).length]));
    return {
      schema: "physical-bridge.experience.v0.1", version: VERSION,
      source: { file: sourceFile, sha256: sourceSha256, adapter: format, adapterDescription: cfg.description, dataKind: options.synthetic ? "synthetic" : "user_supplied_unverified", frameTransform: {...cfg, axes: [...cfg.axes], translationM: [...cfg.translationM]}, timeOriginRaw: start },
      units: { time: "s", position: "m", force: "N (magnitude)" },
      samples, quality: { sampleCount: samples.length, missingCounts, gapsOverHalfSecond: gaps, warnings: [
        "Adapter calibration and sensor semantics are supplied assumptions, not independently verified.",
        "Positions are translation only; orientation, joint actions and contact geometry are absent.",
        ...(missingCounts.held ? ["Some held observations are missing; adjacent transitions may be unknown."] : []),
        ...(missingCounts.forceN ? ["Unobserved force remains null; not safe for force-conditioned transfer."] : []),
        ...(gaps.length ? ["Long gaps are not interpolated; candidate extraction skips them."] : [])
      ] }
    };
  }
  const norm = a => Math.hypot(...a);
  const delta = (a,b) => a && b ? b.map((x,i) => rounded(x-a[i])) : null;
  // Accumulate net displacement over a bounded time window. Never span a
  // stationary, missing or released interval. Mark every supporting sample.
  function carryIntervals(samples) {
    const moving = new Uint8Array(samples.length);
    let anchor = 0;
    for (let i=1;i<samples.length;i++) {
      const a=samples[i-1], b=samples[i];
      const step=delta(a.objectPositionM,b.objectPositionM);
      if (!a.held || !b.held || !step || !norm(step) || rounded(b.timeS-a.timeS)>0.5) {
        anchor=i;
        continue;
      }
      while (anchor<i-1 && rounded(b.timeS-samples[anchor].timeS)>0.5) anchor++;
      if (norm(delta(samples[anchor].objectPositionM,b.objectPositionM))>=EPS) {
        moving.fill(1,anchor+1,i+1);
        anchor=i;
      }
    }
    return moving;
  }
  function abstract(dataset) {
    const a = dataset.samples, candidates = [], counts = {unknown:0, other:0};
    const carry=carryIntervals(a);
    for (let i=1;i<a.length;i++) {
      const before = a[i-1], after = a[i], d = delta(before.objectPositionM,after.objectPositionM);
      const duration = rounded(after.timeS-before.timeS);
      if (before.held === null || after.held === null || duration > 0.5) { counts.unknown++; continue; }
      let kind;
      if (!before.held && after.held) kind="acquire";
      else if (before.held && !after.held) kind="release";
      else if (carry[i]) kind="carry";
      else { if (before.held && after.held && !d) counts.unknown++; else counts.other++; continue; }
      const prev = candidates.at(-1);
      if (kind === "carry" && prev?.kind === "carry" && prev.endIndex === i-1) {
        prev.endIndex = i; prev.endS = after.timeS;
        prev.effect = { held: after.held, objectPositionM: after.objectPositionM };
        prev.displacementM = delta(prev.precondition.objectPositionM,after.objectPositionM);
        prev.sourceLines.push(after.provenance.sourceLine);
        prev.forceObservedAll = prev.forceObservedAll && after.forceN !== null;
      } else candidates.push({
        id: "candidate-" + (candidates.length+1), kind, status:"observed_transition_candidate_not_verified_skill",
        startIndex:i-1,endIndex:i,startS:before.timeS,endS:after.timeS,
        precondition: {held:before.held, objectPositionM:before.objectPositionM},
        effect: {held:after.held, objectPositionM:after.objectPositionM},
        displacementM:d, forceObservedAll:before.forceN!==null && after.forceN!==null,
        sourceLines:[before.provenance.sourceLine,after.provenance.sourceLine],
        transferStatus:"requires_target_robot_and_physical_validation"
      });
    }
    return { schema:"physical-bridge.candidates.v0.1", thresholds:{minObjectDisplacementM:EPS,maxAdjacentGapS:0.5,maxCarryWindowS:0.5}, candidates, skippedIntervals:counts, note:"Candidates are observed endpoint changes, not causal explanations, success labels, replay policies or executable commands. No labelled action from tool motion alone." };
  }
  function convert(text, format, opts) {
    const experience = normalize(text,format,opts);
    return { experience, abstraction: abstract(experience) };
  }
  const sampleRows=[
    {t:0,p:[100,0,200],o:[200,0,20],h:false,f:0,r:null},
    {t:100,p:[200,0,20],o:[200,0,20],h:false,f:0,r:null},
    {t:200,p:[200,0,20],o:[200,0,20],h:true,f:5,r:null},
    {t:300,p:[200,0,80],o:[200,0,80],h:true,f:5,r:null},
    {t:400,p:[300,0,80],o:[300,0,80],h:true,f:4,r:null},
    {t:500,p:[300,0,20],o:[300,0,20],h:true,f:null,r:null},
    {t:600,p:[300,0,20],o:[300,0,20],h:false,f:0,r:"success"},
    {t:700,p:[300,0,200],o:[300,0,20],h:false,f:0,r:null}
  ];
  const toB = p => [p[1]/10,(500-p[0])/10,p[2]/10];
  function example(format) {
    if (format === "csv") return [cols.join(","), ...sampleRows.map(s=>[s.t,...s.p,...s.o,+s.h,s.f??"",s.r??""].join(","))].join("\n");
    if (format === "jsonl") return sampleRows.map(s=>JSON.stringify({ts_s:(1000+s.t)/1000,tcp_cm:toB(s.p),object_cm:toB(s.o),held:s.h,force_mN:s.f===null?null:s.f*1000,result:s.r})).join("\n");
    throw Error("Unsupported example format");
  }
  const projection = res => ({samples:res.experience.samples.map(s=>[s.timeS,s.toolPositionM,s.objectPositionM,s.held,s.forceN,s.outcome]),candidates:res.abstraction.candidates.map(c=>[c.kind,c.startIndex,c.endIndex,c.displacementM,c.forceObservedAll])});
  return {VERSION,convert,normalize,abstract,example,projection,spec};
});
