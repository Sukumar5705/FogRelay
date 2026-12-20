const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
export async function api(path, body, method = body ? "POST" : "GET") {
  const response = await fetch(API_BASE + "/api/" + path, {
    method,
    ...(body
      ? {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {}),
  });
  const j = await response.json().catch(() => null);
  if (!j || !response.ok || j.success === false)
    throw Error(
      j?.error || "Backend request failed. Check the API URL and server availability.",
    );
  return j;
}
export const id = (r) => [r.train_number, r.start_date, r.seq].join("|");
export async function options(s, day) {
  const next = new Date(Date.parse(day) + 86400000).toISOString().slice(0, 10);
  async function load(date, event) {
    let { trains } = await api(
      "trains?" + new URLSearchParams({ station: s, date, event, limit: 500 }),
    );
    return trains
      .map((r) => {
        let time = r["scheduled_" + event];
        return {
          ...r,
          time,
          id: id(r),
          label:
            r.train_number +
            " · " +
            r.train_name +
            " · " +
            time.slice(8, 10) +
            "/" +
            time.slice(5, 7) +
            " " +
            time.slice(11, 16),
        };
      })
      .sort((a, b) => a.time.localeCompare(b.time));
  }
  const [incoming, b, c] = await Promise.all([
    load(day, "arrival"),
    load(day, "departure"),
    load(next, "departure"),
  ]);
  return { incoming, outgoing: b.concat(c) };
}
export async function check(q) {
  let a = q.aId,
    b = q.bId;
  if (!a || !b) {
    const lists = await options(q.s, q.day);
    a ??= lists.incoming.find((x) => x.train_number === q.a)?.id;
    b ??= lists.outgoing.find((x) => x.train_number === q.b)?.id;
  }
  function stop(key) {
    if (!key) throw Error("Select two scheduled trains for this date.");
    const [train_number, start_date, n] = key.split("|");
    return { train_number, start_date, seq: Number(n) };
  }
  const form = { ...q, aId: a, bId: b };
  delete form.uid;
  const body = {
    mode: "historical_replay",
    connecting_station: q.s,
    destination_station: q.dest,
    incoming: stop(a),
    outgoing: stop(b),
    transfer: {
      base_minutes: +q.minutes,
      luggage: !!q.luggage,
      mobility_assistance: !!q.mobility_assistance,
      platform_unknown: !!q.platform_unknown,
    },
    planner: form,
  };
  let base = await api("assess", body);
  function shift(v, x) {
    if (!x)
      throw Error(
        "No historical delay range for this simulation. Clear the override or select another train.",
      );
    const delta = +v - x.estimated_delay;
    return {
      estimated_delay: +v,
      lower_delay: x.lower_delay + delta,
      upper_delay: x.upper_delay + delta,
    };
  }
  if (q.da !== "") body.incoming_delay = shift(q.da, base.arrival_interval);
  if (q.db !== "") body.outgoing_delay = shift(q.db, base.departure_interval);
  const arrival = base.incoming_train.scheduled_time;
  body.assessment_time = new Date(
    Date.parse(arrival) +
      60000 *
        ((body.incoming_delay || base.arrival_interval)?.lower_delay ?? 0) -
      60000,
  ).toISOString();
  const result = await api("recover", body);
  const c = result.original_connection;
  return {
    form: { ...form, uid: q.uid },
    body,
    risk: c.assessment,
    minutes: c.transfer.required_transfer_minutes,
    names: [c.incoming_train.train_name, c.connecting_train.train_name],
    times: [arrival, c.connecting_train.scheduled_time],
    alts: [...result.recovery.recommended, ...result.recovery.backup_options],
    at: body.assessment_time,
  };
}
