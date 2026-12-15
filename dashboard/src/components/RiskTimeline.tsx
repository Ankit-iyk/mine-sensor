'use client';

import React from 'react';

interface Point {
  day: number;
  depth_mm: number;
  low_mm: number;
  high_mm: number;
}

export interface Outlook {
  history: Point[];
  events?: { day: number; text: string }[];
  prediction?: {
    days: Point[];
    levels: {
      name: 'Watch' | 'Warning' | 'Danger';
      depth_mm: number;
      reached_day: number | null;
      chance_3_days: number;
      chance_10_days: number;
      likely_day: number | null;
    }[];
  } | null;
}

const COLOURS = { Watch: '#eab308', Warning: '#f97316', Danger: '#ef4444' };
const DEMO_LAST_DAY = 29;
const WIDTH = 640;
const HEIGHT = 220;

const percent = (share: number) =>
  share > 0.95 ? 'over 95%' : share < 0.05 ? 'under 5%' : `${Math.round(share * 20) * 5}%`;

function Chart({ outlook, day, limit }: { outlook: Outlook; day: number; limit: number }) {
  const past = outlook.history;
  const ahead = outlook.prediction?.days ?? [];
  const first = past.length ? past[0].day : day;
  const last = Math.max(day + 10, first + 10);
  const top = 1.25 * limit;
  const x = (value: number) => 8 + ((value - first) / (last - first)) * (WIDTH - 16);
  const y = (depth: number) => HEIGHT - 18 - (Math.min(depth, top) / top) * (HEIGHT - 26);
  const line = (points: Point[]) => points.map((p) => `${x(p.day)},${y(p.depth_mm)}`).join(' ');
  const band = (points: Point[]) =>
    [
      ...points.map((p) => `${x(p.day)},${y(p.high_mm)}`),
      ...[...points].reverse().map((p) => `${x(p.day)},${y(p.low_mm)}`),
    ].join(' ');
  const levels: [keyof typeof COLOURS, number, number][] = [
    ['Watch', 0.25, 0.5],
    ['Warning', 0.5, 1],
    ['Danger', 1, 1.25],
  ];
  const latest = past[past.length - 1];

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      role="img"
      aria-label="Depth so far and predicted range for the next 10 days"
      style={{ width: '100%', background: '#0b1220', borderRadius: '12px' }}
    >
      {levels.map(([name, from, to]) => (
        <g key={name}>
          <rect x={0} width={WIDTH} y={y(to * limit)} height={y(from * limit) - y(to * limit)} fill={COLOURS[name]} fillOpacity={0.09} />
          <text x={8} y={y(from * limit) - 3} fill={COLOURS[name]} fontSize={11}>
            {name} {Math.round(from * limit)} mm
          </text>
        </g>
      ))}
      {past.length > 0 && (
        <>
          <polygon points={band(past)} fill="#38bdf8" fillOpacity={0.18} />
          <polyline points={line(past)} fill="none" stroke="#38bdf8" strokeWidth={2.5} />
        </>
      )}
      {ahead.length > 0 && latest && (
        <>
          <polygon points={band([{ ...latest, low_mm: latest.depth_mm, high_mm: latest.depth_mm }, ...ahead])} fill="#c4b5fd" fillOpacity={0.2} />
          <polyline points={line([latest, ...ahead])} fill="none" stroke="#c4b5fd" strokeWidth={2.5} strokeDasharray="6 4" />
        </>
      )}
      <line x1={x(day)} x2={x(day)} y1={4} y2={HEIGHT - 16} stroke="#e2e8f0" strokeWidth={1} strokeDasharray="2 3" />
      <text x={x(day)} y={HEIGHT - 4} fill="#e2e8f0" fontSize={11} textAnchor="middle">today · day {day}</text>
      <text x={8} y={HEIGHT - 4} fill="#64748b" fontSize={11}>day {first}</text>
      <text x={WIDTH - 8} y={HEIGHT - 4} fill="#64748b" fontSize={11} textAnchor="end">day {Math.round(last)}</text>
    </svg>
  );
}

export function RiskTimeline({
  outlook,
  day,
  limit,
  replay,
}: {
  outlook: Outlook;
  day: number;
  limit: number;
  replay: { held: boolean; hold: (day: number | null) => void } | null;
}) {
  const prediction = outlook.prediction;
  const button = {
    background: 'none',
    border: '1px solid #334155',
    borderRadius: '6px',
    color: '#cbd5e1',
    padding: '4px 12px',
    cursor: 'pointer',
  } as const;

  return (
    <div style={{ gridColumn: '1 / -1' }}>
      <h3 style={{ fontSize: '0.95rem', marginBottom: '10px' }}>RISK TIMELINE</h3>
      <Chart outlook={outlook} day={day} limit={limit} />

      {replay && (
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', margin: '10px 0' }}>
          <button type="button" style={button} onClick={() => replay.hold(replay.held ? null : day)}>
            {replay.held ? 'Play' : 'Pause'}
          </button>
          <input
            type="range"
            min={0}
            max={DEMO_LAST_DAY}
            value={day}
            aria-label="Choose a day"
            onChange={(event) => replay.hold(Number(event.target.value))}
            style={{ flex: 1 }}
          />
        </div>
      )}

      {prediction ? (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '10px', marginTop: '10px' }}>
          {prediction.levels.map((level) => (
            <div key={level.name} style={{ border: '1px solid #1e293b', borderLeft: `4px solid ${COLOURS[level.name]}`, borderRadius: '8px', padding: '10px 12px' }}>
              <p style={{ color: COLOURS[level.name], fontWeight: 700 }}>{level.name}</p>
              {level.reached_day !== null ? (
                <p style={{ fontSize: '1.1rem', fontWeight: 600 }}>Reached on day {level.reached_day}</p>
              ) : (
                <>
                  <p style={{ fontSize: '1.1rem', fontWeight: 600 }}>{percent(level.chance_10_days)} within 10 days</p>
                  <p style={{ color: '#94a3b8', fontSize: '0.8rem' }}>
                    {percent(level.chance_3_days)} within 3 days
                    {level.likely_day !== null && ` · most likely by day ${level.likely_day}`}
                  </p>
                </>
              )}
            </div>
          ))}
        </div>
      ) : (
        <p style={{ color: '#94a3b8', marginTop: '10px' }}>
          Prediction starts after four days of confirmed sinking.
        </p>
      )}

      {outlook.events && outlook.events.length > 0 && (
        <ol style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', listStyle: 'none', marginTop: '12px', padding: 0 }}>
          {outlook.events.map((event) => (
            <li key={event.text} style={{ border: '1px solid #1e293b', borderRadius: '999px', padding: '4px 12px', fontSize: '0.8rem', color: '#cbd5e1' }}>
              <strong>Day {event.day}</strong> · {event.text}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
