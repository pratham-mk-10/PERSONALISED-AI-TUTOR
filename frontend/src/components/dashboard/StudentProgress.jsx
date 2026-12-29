import React, { useEffect, useState } from "react";
import { getStudentDashboard } from "../../services/api";

const pct = (v) => (v === null || v === undefined ? "—" : `${v}%`);
const score = (v) => (v === null || v === undefined ? "—" : `${v} / 10`);

function SummaryCard({ label, value }) {
  return (
    <div style={styles.card}>
      <div style={styles.cardValue}>{value}</div>
      <div style={styles.cardLabel}>{label}</div>
    </div>
  );
}

function Bar({ value, color = "#3B82F6" }) {
  const width = Math.max(0, Math.min(100, value || 0));
  return (
    <div style={styles.barTrack}>
      <div style={{ ...styles.barFill, width: `${width}%`, background: color }} />
    </div>
  );
}

// Accuracy per day as a line. Drawn in plain SVG, no chart library.
function AccuracyChart({ daily }) {
  if (!daily || daily.length < 2) {
    return (
      <p style={styles.muted}>
        A trend line appears once you have answered questions on two or more days.
      </p>
    );
  }
  const W = 640;
  const H = 200;
  const pad = 28;
  const xFor = (i) => pad + (i * (W - 2 * pad)) / (daily.length - 1);
  const yFor = (v) => H - pad - ((v || 0) / 100) * (H - 2 * pad);
  const points = daily.map((d, i) => `${xFor(i)},${yFor(d.accuracy)}`).join(" ");

  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", maxWidth: W }} role="img" aria-label="Daily accuracy">
      {[0, 50, 100].map((g) => (
        <g key={g}>
          <line x1={pad} x2={W - pad} y1={yFor(g)} y2={yFor(g)} stroke="rgba(255,255,255,0.08)" />
          <text x={4} y={yFor(g) + 4} fill="#94A3B8" fontSize="11">{g}%</text>
        </g>
      ))}
      <polyline points={points} fill="none" stroke="#3B82F6" strokeWidth="2.5" />
      {daily.map((d, i) => (
        <circle key={d.date} cx={xFor(i)} cy={yFor(d.accuracy)} r="4" fill="#60A5FA">
          <title>{`${d.date}: ${d.correct}/${d.answers} correct (${pct(d.accuracy)})`}</title>
        </circle>
      ))}
    </svg>
  );
}

export default function StudentProgress({ studentId, onBack }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    getStudentDashboard(studentId)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e?.message || "Could not load your progress."))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [studentId]);

  return (
    <div style={styles.page}>
      <div style={styles.header}>
        <button style={styles.backBtn} onClick={onBack}>← Back</button>
        <h1 style={styles.title}>My progress</h1>
      </div>

      {loading && <p style={styles.muted}>Loading your progress…</p>}
      {error && <p style={styles.error}>{error}</p>}

      {data && data.summary.answers === 0 && data.summary.descriptive_attempts === 0 && (
        <p style={styles.muted}>No answers yet. Finish a quiz and your progress will appear here.</p>
      )}

      {data && (data.summary.answers > 0 || data.summary.descriptive_attempts > 0) && (
        <>
          <div style={styles.cards}>
            <SummaryCard label="Questions answered" value={data.summary.answers} />
            <SummaryCard label="Accuracy" value={pct(data.summary.accuracy)} />
            <SummaryCard
              label="Topics started / completed"
              value={`${data.summary.topics_started} / ${data.summary.topics_completed}`}
            />
            <SummaryCard label="Average written score" value={score(data.summary.avg_descriptive_score)} />
          </div>

          <section style={styles.section}>
            <h2 style={styles.h2}>Accuracy over time</h2>
            <AccuracyChart daily={data.daily} />
          </section>

          <section style={styles.section}>
            <h2 style={styles.h2}>By topic</h2>
            {data.topics.length === 0 ? (
              <p style={styles.muted}>No topics yet.</p>
            ) : (
              <table style={styles.table}>
                <thead>
                  <tr>
                    <th style={styles.th}>Topic</th>
                    <th style={styles.th}>Answers</th>
                    <th style={styles.th}>Accuracy</th>
                    <th style={styles.th}>Written score</th>
                    <th style={styles.th}>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.topics.map((t) => (
                    <tr key={t.topic}>
                      <td style={styles.td}>{t.topic || "Unnamed topic"}</td>
                      <td style={styles.td}>{t.answers}</td>
                      <td style={styles.td}>
                        {pct(t.accuracy)}
                        <Bar value={t.accuracy} />
                      </td>
                      <td style={styles.td}>{score(t.avg_descriptive_score)}</td>
                      <td style={styles.td}>{t.status || "in progress"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section style={styles.section}>
            <h2 style={styles.h2}>Most frequent misconceptions</h2>
            {data.top_misconceptions.length === 0 ? (
              <p style={styles.muted}>No misconceptions recorded yet.</p>
            ) : (
              data.top_misconceptions.map((m) => {
                const max = data.top_misconceptions[0].count || 1;
                return (
                  <div key={m.tag} style={styles.misRow}>
                    <div style={styles.misLabel}>{m.title}</div>
                    <Bar value={(m.count / max) * 100} color="#F59E0B" />
                    <div style={styles.misCount}>{m.count}</div>
                  </div>
                );
              })
            )}
          </section>

          <section style={styles.section}>
            <h2 style={styles.h2}>Recent written answers</h2>
            {data.recent_descriptive.length === 0 ? (
              <p style={styles.muted}>No written answers graded yet.</p>
            ) : (
              <ul style={styles.list}>
                {data.recent_descriptive.map((r, i) => (
                  <li key={`${r.created_at}-${i}`} style={styles.listItem}>
                    <span>{r.topic || "Unnamed topic"}</span>
                    <span>{score(r.weighted_score)}</span>
                    <span style={styles.muted}>{r.created_at ? new Date(r.created_at).toLocaleDateString() : ""}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}

const styles = {
  page: { minHeight: "100vh", background: "#0B0F19", color: "#F8FAFC", padding: "24px 32px", fontFamily: "system-ui, sans-serif" },
  header: { display: "flex", alignItems: "center", gap: 16, marginBottom: 20 },
  backBtn: { padding: "8px 14px", borderRadius: 999, border: "1px solid rgba(255,255,255,0.15)", background: "transparent", color: "#D1D5DB", cursor: "pointer" },
  title: { fontSize: 26, margin: 0 },
  h2: { fontSize: 18, margin: "0 0 12px" },
  cards: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12, marginBottom: 24 },
  card: { background: "rgba(255,255,255,0.05)", borderRadius: 14, padding: 16, border: "1px solid rgba(255,255,255,0.08)" },
  cardValue: { fontSize: 24, fontWeight: 700 },
  cardLabel: { fontSize: 13, color: "#94A3B8", marginTop: 4 },
  section: { background: "rgba(255,255,255,0.03)", borderRadius: 14, padding: 18, marginBottom: 18, border: "1px solid rgba(255,255,255,0.06)" },
  table: { width: "100%", borderCollapse: "collapse" },
  th: { textAlign: "left", fontSize: 13, color: "#94A3B8", padding: "8px 6px", borderBottom: "1px solid rgba(255,255,255,0.08)" },
  td: { padding: "10px 6px", borderBottom: "1px solid rgba(255,255,255,0.05)", verticalAlign: "top" },
  barTrack: { height: 6, borderRadius: 3, background: "rgba(255,255,255,0.08)", marginTop: 6, overflow: "hidden" },
  barFill: { height: "100%", borderRadius: 3 },
  misRow: { display: "grid", gridTemplateColumns: "1fr 2fr 40px", gap: 12, alignItems: "center", marginBottom: 10 },
  misLabel: { fontSize: 14 },
  misCount: { textAlign: "right", color: "#94A3B8" },
  list: { listStyle: "none", padding: 0, margin: 0 },
  listItem: { display: "flex", justifyContent: "space-between", gap: 12, padding: "8px 0", borderBottom: "1px solid rgba(255,255,255,0.05)" },
  muted: { color: "#94A3B8", fontSize: 14 },
  error: { color: "#FCA5A5" },
};
