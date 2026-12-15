'use client';

import React, { useEffect, useState } from 'react';
import { Outlook, RiskTimeline } from './RiskTimeline';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface Report extends Outlook {
  source: 'demo' | 'nodes' | 'survey' | 'survey-simulated';
  day?: number;
  state: 'COLLECTING' | 'QUIET' | 'ONE_SENSOR' | 'CHECKING' | 'SINKING';
  site: { width_m: number; height_m: number; depth_limit_mm: number };
  sensors: { id: string; x: number; y: number; slope_x: number; slope_y: number }[];
  estimate: {
    centre_x_m: number;
    centre_y_m: number;
    centre_uncertainty_m: number;
    depth_mm: number;
    depth_low_mm: number;
    depth_high_mm: number;
    radius_m: number;
    max_slope_mm_per_m: number;
  } | null;
  next_sensor: [number, number] | null;
  forecast: {
    rate_mm_per_day: number | null;
    accelerating: boolean;
    days_to_limit: number | null;
  };
}

const HEADLINES: Record<Report['state'], [string, string]> = {
  COLLECTING: ['Collecting the first day of data', '#94a3b8'],
  QUIET: ['Ground is steady', '#10b981'],
  ONE_SENSOR: ['One sensor moved. Check its mount.', '#f59e0b'],
  CHECKING: ['Possible sinking. Confirming.', '#f59e0b'],
  SINKING: ['Ground is sinking', '#ef4444'],
};

/** Plan view of the site. Site y points north, so it is flipped for SVG. */
function SiteMap({ report }: { report: Report }) {
  const { width_m: width, height_m: height } = report.site;
  const pad = 6;
  const flip = (y: number) => height - y;
  const estimate = report.estimate;
  // Arrows are scaled so that the steepest one is 12 units long at most.
  const steepest = Math.max(4, ...report.sensors.map((s) => Math.hypot(s.slope_x, s.slope_y)));
  const survey = report.source.startsWith('survey');

  return (
    <svg
      viewBox={`${-pad} ${-pad} ${width + 2 * pad} ${height + 2 * pad}`}
      role="img"
      aria-label="Site plan with sensors and the estimated sinking area"
      style={{ width: '100%', maxHeight: '440px', background: '#0b1220', borderRadius: '12px' }}
    >
      <rect x={0} y={0} width={width} height={height} fill="none" stroke="#334155" strokeWidth={0.4} />
      {estimate &&
        // Rings where the ground has sunk 10, 25, 50 and 75% of the deepest point.
        [0.1, 0.25, 0.5, 0.75].map((share) => (
          <circle
            key={share}
            cx={estimate.centre_x_m}
            cy={flip(estimate.centre_y_m)}
            r={estimate.radius_m * Math.sqrt(-Math.log(share) / Math.PI)}
            fill="#ef4444"
            fillOpacity={0.14}
          />
        ))}
      {estimate && (
        <g stroke="#fecaca" fill="none">
          <circle
            cx={estimate.centre_x_m}
            cy={flip(estimate.centre_y_m)}
            r={estimate.centre_uncertainty_m}
            strokeWidth={0.4}
            strokeDasharray="1.5 1.5"
          />
          <path
            d={`M ${estimate.centre_x_m - 2} ${flip(estimate.centre_y_m) - 2} l 4 4 m 0 -4 l -4 4`}
            strokeWidth={0.8}
          />
        </g>
      )}
      {report.sensors.map((sensor) => {
        // The arrow points downhill, toward the sinking.
        const size = Math.hypot(sensor.slope_x, sensor.slope_y);
        const length = size > 1 ? 12 / steepest : 0;
        const tipX = sensor.x + sensor.slope_x * length;
        const tipY = flip(sensor.y + sensor.slope_y * length);
        return (
          <g key={sensor.id}>
            {length > 0 && (
              <>
                <line x1={sensor.x} y1={flip(sensor.y)} x2={tipX} y2={tipY} stroke="#fbbf24" strokeWidth={0.7} />
                <circle cx={tipX} cy={tipY} r={0.9} fill="#fbbf24" />
              </>
            )}
            <circle cx={sensor.x} cy={flip(sensor.y)} r={1.8} fill="#38bdf8">
              <title>{`${sensor.id}: ${size.toFixed(1)} mm per metre`}</title>
            </circle>
            <text x={sensor.x + 2.5} y={flip(sensor.y) - 2} fill="#94a3b8" fontSize={3}>
              {sensor.id}
            </text>
          </g>
        );
      })}
      {report.next_sensor && (
        <g>
          <circle
            cx={report.next_sensor[0]}
            cy={flip(report.next_sensor[1])}
            r={2.6}
            fill="none"
            stroke="#a78bfa"
            strokeWidth={0.6}
            strokeDasharray="1 0.8"
          />
          <text x={report.next_sensor[0]} y={flip(report.next_sensor[1]) + (estimate && report.next_sensor[1] <= estimate.centre_y_m ? 6 : -4)} fill="#c4b5fd" fontSize={3} textAnchor="middle">
            {survey ? 'add a spot here' : 'add a sensor here'}
          </text>
        </g>
      )}
      <path d={`M 0 ${height + 3} h 20`} stroke="#94a3b8" strokeWidth={0.6} />
      <text x={22} y={height + 4} fill="#94a3b8" fontSize={3}>{survey ? '20 cm' : '20 m'}</text>
    </svg>
  );
}

export function GroundTracking() {
  const [report, setReport] = useState<Report | null>(null);
  // null follows the running demo; a number holds that day on screen.
  const [day, setDay] = useState<number | null>(null);

  useEffect(() => {
    let busy = false;
    let active = true;
    const load = async () => {
      if (busy) return;
      busy = true;
      try {
        const query = day === null ? '' : `?day=${day}`;
        const response = await fetch(`${API}/api/tracking${query}`, { cache: 'no-store' });
        if (response.ok && active) setReport(await response.json());
      } catch {
        if (active) setReport(null);
      } finally {
        busy = false;
      }
    };
    load();
    const timer = setInterval(load, 1500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [day]);

  if (!report) return null;
  const [headline, colour] = HEADLINES[report.state];
  const { estimate, forecast } = report;
  const survey = report.source.startsWith('survey');
  const unit = survey ? 'cm' : 'm';
  const source = {
    demo: `Demo · day ${report.day}`,
    nodes: 'Live nodes',
    survey: 'Tabletop survey',
    'survey-simulated': 'Simulated tabletop survey',
  }[report.source];
  const facts: [string, string][] = !estimate
    ? []
    : survey
      ? [
          ['Depth (rough)', `${estimate.depth_mm.toFixed(0)} mm (${estimate.depth_low_mm.toFixed(0)}–${estimate.depth_high_mm.toFixed(0)})`],
          ['Steepest slope', `${estimate.max_slope_mm_per_m.toFixed(0)} mm per metre`],
        ]
      : [
        ['Deepest point', `${estimate.depth_mm.toFixed(0)} mm (${estimate.depth_low_mm.toFixed(0)}–${estimate.depth_high_mm.toFixed(0)})`],
        ['Sinking rate', forecast.rate_mm_per_day === null ? 'measuring' : `${forecast.rate_mm_per_day.toFixed(1)} mm/day${forecast.accelerating ? ', speeding up' : ''}`],
        ['Steepest slope', `${estimate.max_slope_mm_per_m.toFixed(1)} mm per metre`],
      ];

  return (
    <section
      aria-label="Ground tracking"
      className="glass-panel"
      style={{ padding: '20px', marginBottom: '20px', display: 'grid', gap: '20px', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))' }}
    >
      <div>
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: '12px', marginBottom: '12px' }}>
          <h2 style={{ fontSize: '1.05rem' }}>GROUND TRACKING</h2>
          <span style={{ color: '#94a3b8', fontSize: '0.8rem' }}>
            {source}
            {survey && (
              <button
                type="button"
                onClick={() => fetch(`${API}/api/tracking/survey`, { method: 'DELETE' })}
                style={{ marginLeft: '10px', background: 'none', border: '1px solid #334155', borderRadius: '6px', color: '#cbd5e1', padding: '2px 8px', cursor: 'pointer' }}
              >
                Close
              </button>
            )}
          </span>
        </div>
        <SiteMap report={report} />
      </div>
      <div>
        <p style={{ fontSize: '1.4rem', fontWeight: 700, color: colour }}>{survey && report.state === 'SINKING' ? 'Dent found' : headline}</p>
        {estimate && (
          <p style={{ color: '#94a3b8', marginTop: '4px' }}>
            Centre {estimate.centre_x_m.toFixed(0)} {unit} {survey ? 'right' : 'east'},{' '}
            {estimate.centre_y_m.toFixed(0)} {unit} {survey ? 'up' : 'north'}, within{' '}
            {estimate.centre_uncertainty_m.toFixed(0)} {unit}
          </p>
        )}
        <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '8px 16px', margin: '16px 0' }}>
          {facts.map(([label, value]) => (
            <React.Fragment key={label}>
              <dt style={{ color: '#94a3b8' }}>{label}</dt>
              <dd style={{ fontWeight: 600 }}>{value}</dd>
            </React.Fragment>
          ))}
        </dl>
      </div>
      {!survey && (
        <RiskTimeline
          outlook={report}
          day={report.day ?? 0}
          limit={report.site.depth_limit_mm}
          replay={report.source === 'demo' ? { held: day !== null, hold: setDay } : null}
        />
      )}
    </section>
  );
}
