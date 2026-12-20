import React, { useState as state, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  TrainFront,
  Bookmark,
  ArrowRight,
  ArrowUpRight,
  Clock3,
  SlidersHorizontal,
  CloudSun,
  Plus,
  X,
  Trash2,
  TriangleAlert,
  CheckCircle2,
  History,
  MapPin,
  ChevronRight,
} from "lucide-react";
import "@fontsource-variable/manrope";
import "./style.css";
const sample = {
  s: "CNB",
  dest: "NDLS",
  a: "15206",
  b: "12419",
  minutes: 20,
  day: "2026-12-16",
  da: "",
  db: "",
};
const cities = {
  CNB: "Kanpur Central",
  NDLS: "New Delhi",
  JBP: "Jabalpur",
  SC: "Secunderabad",
  HYB: "Hyderabad",
  LKO: "Lucknow",
  BCT: "Mumbai Central",
  HWH: "Howrah",
  BZA: "Vijayawada",
  MAS: "Chennai Central",
  SBC: "Bengaluru",
  BPL: "Bhopal",
  GZB: "Ghaziabad",
  ALJN: "Aligarh",
  PRYJ: "Prayagraj",
  NZM: "Hazrat Nizamuddin",
};
const city = (s) => cities[s] || s;
const fmt = (
  v,
  opts = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" },
) =>
  v
    ? new Date(v).toLocaleString("en-GB", { timeZone: "Asia/Kolkata", ...opts })
    : "—";
const date = (v) => fmt(v, { day: "numeric", month: "short", year: "numeric" });
const sign = (n) =>
  n == null ? "—" : (n > 0 ? "+" : "") + Number(n.toFixed(1));
import { api, check, options } from "./client";
import directory from "./stations.json";
const stations = Object.entries(directory).map(([id, name]) => ({
  id,
  title: cities[id] || name || id,
  subtitle: id,
  search: name,
}));
Object.entries(directory).forEach(([code, name]) => {
  if (name && !cities[code]) cities[code] = name;
});
function Picker({
  label,
  placeholder,
  items,
  value,
  change,
  disabled,
  empty,
  exclude,
  wide,
}) {
  const [query, Q] = state(""),
    [open, O] = state(false),
    [index, K] = state(0),
    [touched, T] = state(false);
  const uid = React.useId(),
    selected = items.find((x) => x.id === value);
  const norm = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
  const term = norm(query);
  const matches = React.useMemo(() => {
    const groups = [[], [], [], []];
    for (const x of items) {
      const code = norm(x.subtitle),
        title = norm(x.title);
      if (query.trim() && !term) continue;
      if (!term || code === term || title === term) groups[0].push(x);
      else if (code.startsWith(term)) groups[1].push(x);
      else if (title.startsWith(term)) groups[2].push(x);
      else if (
        title.includes(term) ||
        code.includes(term) ||
        norm(x.search || "").includes(term)
      )
        groups[3].push(x);
    }
    return groups.flat();
  }, [items, term, query]);
  const [count, L] = state(30);
  const rows = matches.slice(0, count);
  const invalid =
    !disabled &&
    !selected &&
    ((query.trim() && !matches.length) || (touched && !open));
  const choose = (x) => {
    if (!x || x.id === exclude) return;
    change(x.id);
    Q("");
    O(false);
    K(0);
    T(false);
  };
  useEffect(() => {
    if (open)
      document
        .getElementById(uid + "-" + index)
        ?.scrollIntoView({ block: "nearest" });
  }, [index, open]);
  return (
    <div
      className={"pick " + (wide ? "wide" : "")}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) {
          O(false);
          T(true);
        }
      }}
    >
      <label htmlFor={uid}>{label}</label>
      <div className={"box " + (selected ? "valid" : invalid ? "invalid" : "")}>
        <input
          id={uid}
          role="combobox"
          autoComplete="off"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={uid + "-list"}
          aria-activedescendant={
            open && rows[index] ? uid + "-" + index : undefined
          }
          aria-invalid={!!invalid}
          aria-describedby={uid + "-hint"}
          disabled={disabled}
          placeholder={placeholder}
          value={selected ? selected.title + " · " + selected.subtitle : query}
          onFocus={(e) => {
            e.target.select();
            O(true);
            K(0);
          }}
          onClick={(e) => {
            if (selected) e.target.select();
            O(true);
          }}
          onChange={(e) => {
            Q(e.target.value);
            if (value) change("");
            K(0);
            L(30);
            O(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && open) {
              e.preventDefault();
              e.stopPropagation();
              O(false);
            }
            if (["ArrowDown", "ArrowUp"].includes(e.key)) {
              e.preventDefault();
              O(true);
              const n = Math.max(
                0,
                Math.min(
                  matches.length - 1,
                  index + (e.key === "ArrowDown" ? 1 : -1),
                ),
              );
              K(n);
              L(Math.max(count, n + 1));
            }
            if (e.key === "Enter" && open) {
              e.preventDefault();
              choose(rows[index]);
            }
          }}
        />
        {selected && <CheckCircle2 />}
      </div>
      <small id={uid + "-hint"} aria-live="polite">
        {!disabled &&
          !selected &&
          (query.trim() && !matches.length
            ? empty
            : matches.length === 1 && matches[0].id === exclude
              ? "Choose a different station."
              : touched && !open
                ? "Select an option from the list."
                : open
                  ? matches.length + " matches · choose one"
                  : "")}
      </small>
      {open && !disabled && rows.length > 0 && (
        <div
          role="listbox"
          id={uid + "-list"}
          className="choices"
          onScroll={(e) => {
            let el = e.currentTarget;
            if (el.scrollHeight - el.scrollTop - el.clientHeight < 40)
              L(count + 30);
          }}
        >
          {rows.map((x, i) => (
            <div
              role="option"
              key={x.id}
              id={uid + "-" + i}
              aria-disabled={x.id === exclude}
              aria-selected={i === index}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(x)}
            >
              <div>
                {x.title}
                <small>
                  {x.note || (x.id === exclude ? "Already selected" : "")}
                </small>
              </div>
              <b>{x.subtitle}</b>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
function Editor({ initial, close, submit, error, busy }) {
  const [f, set] = state(initial),
    [days, dates] = state([
      "2026-12-15",
      "2026-12-16",
      "2026-12-17",
      "2026-12-18",
    ]),
    [arrivals, A] = state(null),
    [departures, B] = state(null),
    [issue, I] = state(""),
    [buffer, U] = state(null);
  const update = (x) => set((old) => ({ ...old, ...x }));
  const clearB = { b: "", bId: null, db: "" },
    clearA = { ...clearB, a: "", aId: null, da: "" };
  useEffect(() => {
    api("replay/dates")
      .then((x) => dates(x.available_dates))
      .catch((e) => I(e.message));
  }, []);
  const row = (r, event) => {
    const time = r["scheduled_" + event],
      seq = r.boarding_seq ?? r.seq;
    return {
      id: [r.train_number, r.start_date, seq].join("|"),
      title: r.train_name,
      subtitle: r.train_number,
      note: date(time) + " · " + fmt(time) + " IST",
      time,
      num: r.train_number,
    };
  };
  useEffect(() => {
    let active = true;
    A(null);
    I("");
    if (f.s)
      api(
        "trains?" +
          new URLSearchParams({
            station: f.s,
            date: f.day,
            event: "arrival",
            limit: 500,
          }),
      )
        .then((x) => {
          if (active)
            A(
              x.trains
                .map((t) => row(t, "arrival"))
                .sort((a, b) => a.time.localeCompare(b.time)),
            );
        })
        .catch((e) => active && I(e.message));
    return () => {
      active = false;
    };
  }, [f.s, f.day]);
  const incoming = arrivals?.find((x) => x.id === f.aId);
  useEffect(() => {
    let active = true;
    B(null);
    if (incoming && f.dest) {
      I("");
      Promise.all(
        [
          f.day,
          new Date(Date.parse(f.day) + 86400000).toISOString().slice(0, 10),
        ].map((day) =>
          api(
            "direct-trains?" +
              new URLSearchParams({
                source: f.s,
                destination: f.dest,
                date: day,
                limit: 500,
              }),
          ),
        ),
      )
        .then((groups) => {
          if (active)
            B(
              groups
                .flatMap((x) => x.trains)
                .map((t) => row(t, "departure"))
                .filter(
                  (x) => x.time > incoming.time && x.num !== incoming.num,
                ),
            );
        })
        .catch((e) => active && I(e.message));
    }
    return () => {
      active = false;
    };
  }, [incoming, f.dest]);
  const outgoing = departures?.find((x) => x.id === f.bId);
  const validBase =
    Number.isInteger(+f.minutes) && +f.minutes > 0 && +f.minutes <= 180;
  useEffect(() => {
    let active = true;
    U(null);
    const t = setTimeout(() => {
      if (validBase)
        api("transfer-buffer", {
          base_minutes: +f.minutes,
          luggage: !!f.luggage,
          platform_unknown: !!f.platform_unknown,
          mobility_assistance: !!f.mobility_assistance,
        })
          .then((x) => active && U(x.required_transfer_minutes))
          .catch((e) => active && I(e.message));
    }, 150);
    return () => {
      active = false;
      clearTimeout(t);
    };
  }, [f.minutes, f.luggage, f.platform_unknown, f.mobility_assistance]);
  const gap =
    outgoing && incoming
      ? (Date.parse(outgoing.time) - Date.parse(incoming.time)) / 60000
      : null;
  const ready = outgoing && incoming && buffer && days.includes(f.day) && !busy;
  const station = (k, label, other) => (
    <Picker
      label={label}
      placeholder="Station name or code"
      items={stations}
      value={f[k]}
      exclude={f[other]}
      empty="No matching station. Check the name or code."
      change={(v) => update({ [k]: v, ...(k === "s" ? clearA : clearB) })}
    />
  );
  return (
    <div
      className="veil"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !busy) close();
      }}
    >
      <form
        role="dialog"
        aria-modal="true"
        aria-label="Plan a connection"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) submit(f);
        }}
      >
        <div className="row wide">
          <h2>{initial.uid ? "Edit saved journey" : "Plan a connection"}</h2>
          <button
            type="button"
            disabled={busy}
            aria-label="Close"
            onClick={close}
          >
            <X />
          </button>
        </div>
        {station("s", "Change trains at", "dest")}
        {station("dest", "Final destination", "s")}
        <label className="wide">
          Arrival date at interchange · IST
          <select
            value={f.day}
            onChange={(e) => update({ day: e.target.value, ...clearA })}
          >
            {days.map((d) => (
              <option key={d} value={d}>
                {date(d)} · Historical replay
              </option>
            ))}
          </select>
        </label>
        <Picker
          wide
          key={"a" + f.s + f.day}
          label="Incoming train"
          placeholder={
            !f.s
              ? "Choose an interchange first"
              : !arrivals
                ? "Finding arrivals…"
                : !arrivals.length
                  ? "No arrivals on this date"
                  : "Search by train name or number"
          }
          items={arrivals || []}
          disabled={!arrivals?.length}
          value={f.aId}
          change={(v) =>
            update({ aId: v, a: v.split("|")[0], da: "", ...clearB })
          }
          empty="No matching arrival at this station."
        />
        <Picker
          wide
          key={"b" + f.dest + f.aId}
          label="Onward train"
          placeholder={
            !incoming || !f.dest
              ? "Select destination and incoming train first"
              : !departures
                ? "Finding connections…"
                : !departures.length
                  ? "No onward trains found"
                  : "Search departures by name or number"
          }
          items={departures || []}
          disabled={!departures?.length}
          value={f.bId}
          change={(v) => update({ bId: v, b: v.split("|")[0], db: "" })}
          empty="No matching onward service."
        />
        {departures?.length === 0 && (
          <small className="wide">
            No direct departure after this arrival through the following day.
            Try another incoming train or date.
          </small>
        )}
        <label>
          Walking time (minutes)
          <input
            required
            type="number"
            min="1"
            max="180"
            value={f.minutes}
            onChange={(e) => update({ minutes: e.target.value })}
          />
          {!validBase && <small role="alert">Enter 1–180 whole minutes.</small>}
        </label>
        <div className="summary" aria-live="polite">
          {buffer ? (
            <>
              Allow {buffer} min for transfer
              <small>
                {gap == null
                  ? "Includes selected extras"
                  : gap +
                    " min scheduled gap" +
                    (gap < buffer ? " · Tight connection" : "")}
              </small>
            </>
          ) : (
            "Checking transfer time"
          )}
        </div>
        <div className="wide flags">
          {Object.entries({
            luggage: "Luggage",
            platform_unknown: "Unknown platform",
            mobility_assistance: "Mobility assistance",
          }).map(([k, v]) => (
            <label key={k}>
              <input
                type="checkbox"
                checked={!!f[k]}
                onChange={(e) => update({ [k]: e.target.checked })}
              />
              {v}
            </label>
          ))}
        </div>
        <details className="wide" open={initial.da !== "" || initial.db !== ""}>
          <summary>Simulate delays</summary>
          <p>
            Leave blank for historical estimates. Negative minutes mean early.
          </p>
          {["da", "db"].map((k) => (
            <label key={k}>
              {k === "da" ? "Arrival" : "Departure"} delay (min)
              <input
                type="number"
                min="-10080"
                max="10080"
                value={f[k]}
                onChange={(e) => update({ [k]: e.target.value })}
              />
            </label>
          ))}
        </details>
        {(issue || error) && (
          <p className="wide" role="alert">
            {issue || error}
          </p>
        )}
        <button className="primary wide" disabled={!ready}>
          {busy
            ? "Checking…"
            : initial.uid
              ? "Update saved journey"
              : "Check connection"}{" "}
          <ArrowRight />
        </button>
      </form>
    </div>
  );
}
function App() {
  const [p, P] = state(sample),
    [data, D] = state(null),
    [err, E] = state(""),
    [busy, B] = state(false),
    [edit, F] = state(null),
    [page, G] = state("Journey"),
    [weather, W] = state(null),
    [saved, S] = state([]),
    [metrics, H] = state(null),
    [notice, N] = state(""),
    [alerts, A] = state({}),
    [detail, T] = state(null);
  async function run(q) {
    B(true);
    E("");
    try {
      const d = await check(q);
      if (q.uid && edit) {
        await api("journeys/" + q.uid, d.body, "PUT");
        await reload();
        A({});
      }
      D(d);
      P(d.form);
      F(null);
      G("Journey");
      T(null);
      W(null);
      if (import.meta.env.VITE_WEATHER === "true")
        api("weather/" + encodeURIComponent(q.s))
          .then(W)
          .catch(() => W(null));
    } catch (e) {
      E(e.message);
    } finally {
      B(false);
    }
  }
  useEffect(() => {
    run(sample);
    reload();
    api("metrics")
      .then((x) => H(x.metrics))
      .catch(() => {});
  }, []);
  async function reload() {
    try {
      S((await api("journeys")).journeys);
      N("");
    } catch (e) {
      N(e.message);
    }
  }
  async function act(path, method, body) {
    B(true);
    N("");
    try {
      const result = await api("journeys" + path, body, method);
      if (method === "DELETE" && path === "/" + p.uid)
        P({ ...p, uid: undefined });
      if (!path) P({ ...p, uid: result.journey.journey_id });
      await reload();
      A({});
    } catch (e) {
      N(e.message);
    } finally {
      B(false);
    }
  }
  const exists = saved.find(
    (x) =>
      x.journey_id === p.uid ||
      (JSON.stringify(x.request?.planner) ===
        JSON.stringify(data?.body?.planner) &&
        data?.body?.planner),
  );
  const r = data?.risk || {},
    ok = r.risk_status === "Likely feasible",
    missing = r.expected_margin == null;
  const open = (q) => {
    E("");
    F(q);
  };
  return (
    <>
      <header>
        <nav>
          <strong>
            <i>
              <TrainFront />
            </i>
            FogRelay
          </strong>
          {["Journey", "Saved"].map((x) => (
            <button
              key={x}
              className={page === x ? "active" : ""}
              onClick={() => {
                G(x);
                if (x === "Saved") reload();
              }}
            >
              {x}
              {x === "Saved" && <small>{saved.length}</small>}
            </button>
          ))}
          <button
            className="primary"
            onClick={() => open({ ...sample, s: "", a: "", b: "", dest: "" })}
          >
            <Plus /> New journey
          </button>
        </nav>
      </header>
      <main>
        <div className="row intro">
          <h1>{page === "Saved" ? "Saved journeys" : "Connection overview"}</h1>
          <span>
            <History /> Historical replay
          </span>
        </div>
        {err && !edit && (
          <p role="alert">
            {err} <button onClick={() => run(p)}>Retry</button>
          </p>
        )}
        {notice && <p role="alert">{notice}</p>}
        {page === "Saved" ? (
          <article>
            <p>Saved in Flask. Refresh to reassess the stored replay.</p>
            {!saved.length && <h3>No journeys saved yet.</h3>}
            {saved.map((j) => {
              const uid = j.journey_id,
                q = j.request.planner,
                request = j.request;
              return (
                <div className="record" key={uid}>
                  <div className="row saved">
                    <button
                      disabled={!q || busy}
                      onClick={() => run({ ...q, uid })}
                    >
                      {city(request.connecting_station)} →{" "}
                      {request.destination_station ||
                        request.outgoing.train_number}{" "}
                      · {q?.day || request.incoming.start_date} ·{" "}
                      {request.incoming.train_number} /{" "}
                      {request.outgoing.train_number}
                    </button>
                    <strong>{j.risk_status}</strong>
                    <button
                      disabled={busy}
                      onClick={() => act("/" + uid + "/refresh", "POST")}
                    >
                      Refresh
                    </button>
                    <button
                      onClick={async () => {
                        try {
                          const list = (
                            await api("journeys/" + uid + "/alerts")
                          ).alerts;
                          A({ ...alerts, [uid]: alerts[uid] ? null : list });
                        } catch (e) {
                          N(e.message);
                        }
                      }}
                    >
                      Alerts ({j.alerts.length})
                    </button>
                    <button
                      disabled={busy}
                      aria-label="Delete journey"
                      onClick={() => act("/" + uid, "DELETE")}
                    >
                      <Trash2 />
                    </button>
                  </div>
                  {!q && (
                    <small>Earlier record · planner inputs unavailable</small>
                  )}
                  {alerts[uid] &&
                    (alerts[uid].length ? (
                      alerts[uid].map((v) => (
                        <p key={v.alert_id}>
                          {date(v.timestamp)} {fmt(v.timestamp)} · {v.message}
                        </p>
                      ))
                    ) : (
                      <p>No alerts recorded.</p>
                    ))}
                </div>
              );
            })}
          </article>
        ) : !data ? (
          busy && <p>Reading the timetable…</p>
        ) : (
          <>
            <section className="hero">
              <div className="row">
                <b>{date(p.day)} &nbsp; / &nbsp; IST</b>
                <button
                  disabled={busy}
                  onClick={() =>
                    exists
                      ? act("/" + exists.journey_id, "DELETE")
                      : act("", "POST", data.body)
                  }
                >
                  <Bookmark fill={exists ? "currentColor" : "none"} />
                  {exists ? "Unsave" : "Save journey"}
                </button>
              </div>
              <h2>
                {city(p.s)} <ArrowRight /> {city(p.dest)}
              </h2>
              <div className="tools">
                <span>
                  <Clock3 />
                  {data.minutes} min transfer
                </span>
                <button onClick={() => open({ ...p, uid: exists?.journey_id })}>
                  <SlidersHorizontal />
                  Edit journey
                </button>
              </div>
            </section>
            <div className="split">
              <article>
                <div className="row">
                  <h2>Transfer at {p.s}</h2>
                  <small>Estimated · IST</small>
                </div>
                {data.names.map((n, i) => (
                  <div className="leg" key={i}>
                    <i>
                      <TrainFront />
                    </i>
                    <div>
                      <small>
                        {i ? "Departs" : "Arrives"} · {i ? p.b : p.a}
                      </small>
                      <h3>{n.toLowerCase()}</h3>
                    </div>
                    <div>
                      <strong>
                        {fmt(i ? r.estimated_departure : r.estimated_arrival)}
                      </strong>
                      <small>Scheduled {fmt(data.times[i])}</small>
                    </div>
                  </div>
                ))}
                <aside>
                  <CloudSun />
                  {weather?.available
                    ? weather.city +
                      " now · " +
                      weather.temperature +
                      "°C · " +
                      (weather.visibility_meters == null
                        ? "Visibility unknown"
                        : weather.visibility_meters / 1000 + " km visibility")
                    : "Current weather unavailable"}
                </aside>
              </article>
              <article
                className={
                  "risk " +
                  (ok ? "good" : r.risk_status === "Likely missed" ? "bad" : "")
                }
              >
                <div className="row">
                  <h2>Connection risk</h2>
                  {ok ? <CheckCircle2 /> : <TriangleAlert />}
                </div>
                <h4>{r.risk_status}</h4>
                <p>{r.reason}</p>
                {!missing && (
                  <>
                    <div className="row">
                      <strong>{sign(r.expected_margin)} min</strong>
                      <small>Expected spare time</small>
                    </div>
                    <div className="bar">
                      <i
                        style={{
                          left:
                            Math.max(
                              0,
                              Math.min(
                                100,
                                (100 * (r.expected_margin - r.lower_margin)) /
                                  (r.upper_margin - r.lower_margin || 1),
                              ),
                            ) + "%",
                        }}
                      />
                    </div>
                    <div className="row">
                      <small>{sign(r.lower_margin)} min</small>
                      <small>{sign(r.upper_margin)} min</small>
                    </div>
                  </>
                )}
                {(p.da !== "" || p.db !== "") && <b>Simulated delays</b>}
              </article>
            </div>
            <article className="alternatives">
              <div className="row">
                <h2>Alternative trains</h2>
                <small>
                  {p.s} → {p.dest} · 24 h from {fmt(data.at)} IST
                </small>
              </div>
              <div className="grid labels">
                <span>Train</span>
                <span>Departure</span>
                <span>Arrival</span>
                <span>Spare time</span>
                <span>Connection</span>
              </div>
              {data.alts.map((v, i) => (
                <React.Fragment key={i}>
                  <button
                    className="grid"
                    onClick={() => T(detail === i ? null : i)}
                    aria-expanded={detail === i}
                  >
                    <div>
                      <strong>{v.train_name.toLowerCase()}</strong>
                      <small>{v.train_number}</small>
                    </div>
                    <span>
                      {fmt(v.estimated_departure)}
                      <small>{date(v.estimated_departure).slice(0, 6)}</small>
                    </span>
                    <span>
                      {fmt(v.estimated_destination_arrival)}
                      <small>
                        {date(v.estimated_destination_arrival).slice(0, 6)}
                      </small>
                    </span>
                    <span>{sign(v.expected_margin)} min</span>
                    <em className={v.risk_status === "At risk" ? "warn" : ""}>
                      {v.risk_status}
                    </em>
                    <ChevronRight />
                  </button>
                  {detail === i && (
                    <p>
                      Estimated spare time ranges from {sign(v.lower_margin)} to{" "}
                      {sign(v.upper_margin)} minutes after your transfer.{" "}
                      {v.reason}
                    </p>
                  )}
                </React.Fragment>
              ))}
              {!data.alts.length && (
                <p>No alternatives with enough supporting data were found.</p>
              )}
            </article>
            {metrics && (
              <details className="report">
                <summary>Historical validation</summary>
                <p>
                  {metrics.evaluated_connections} evaluated connections ·{" "}
                  {metrics.transfer_margin_mae_minutes} min mean absolute error
                  vs {metrics.baseline_mae_minutes} min using schedules ·{" "}
                  {metrics.relative_mae_improvement_percent}% reduction
                </p>
              </details>
            )}
            <footer>
              Historical estimates in Indian Standard Time. Train operation and
              seat availability are unverified. Current weather is shown
              separately from replay estimates.
            </footer>
          </>
        )}
      </main>
      {edit && (
        <Editor
          initial={edit}
          error={err}
          busy={busy}
          close={() => {
            F(null);
            E("");
          }}
          submit={run}
        />
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
