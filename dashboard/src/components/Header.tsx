'use client';

import React from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { SystemStatus } from '@/types/system';

interface HeaderProps {
  systemStatus: SystemStatus;
  currentTime: string;
  onRefresh?: () => void;
}

const BADGES = {
  LIVE: { label: 'Live', color: '#10b981', title: 'Signed readings from hardware' },
  SIMULATED: { label: 'Demo', color: '#94a3b8', title: 'Readings are generated, not measured' },
  OFFLINE: { label: 'Offline', color: '#f87171', title: 'Cannot reach the backend' },
};

export function Header({ systemStatus, currentTime, onRefresh }: HeaderProps) {
  const badge = systemStatus.last_updated
    ? BADGES[systemStatus.mode]
    : { label: 'Connecting', color: '#94a3b8', title: 'Waiting for the first reading' };

  return (
    <header
      className="glass-panel"
      style={{
        padding: '14px 22px',
        marginBottom: '20px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: '16px',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
        <Activity size={22} color="var(--color-cyan, #06b6d4)" />
        <h1 style={{ fontSize: '1.3rem', fontWeight: 800, color: '#fff', margin: 0 }}>
          SUBSENSE
        </h1>
        <span
          title={badge.title}
          style={{
            padding: '2px 9px',
            borderRadius: '999px',
            border: `1px solid ${badge.color}66`,
            color: badge.color,
            fontSize: '0.72rem',
            fontWeight: 600,
          }}
        >
          {badge.label}
        </span>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
        <span style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: '0.85rem', color: '#cbd5e1' }}>
          {currentTime}
        </span>
        {onRefresh && (
          <button onClick={onRefresh} className="btn-secondary" style={{ padding: '6px 10px' }} title="Refresh">
            <RefreshCw size={13} />
          </button>
        )}
      </div>
    </header>
  );
}
