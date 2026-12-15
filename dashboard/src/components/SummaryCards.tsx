'use client';

import React from 'react';
import { SystemStatus } from '@/types/system';
import { NodeStatus } from '@/components/NodeStatus';

interface SummaryCardsProps {
  systemStatus: SystemStatus;
}

export function SummaryCards({ systemStatus }: SummaryCardsProps) {
  const { overall_mine_status, active_nodes, warning_nodes, active_incidents } = systemStatus;
  const cards = [
    { label: 'Mine status', value: <NodeStatus status={overall_mine_status} size="lg" /> },
    { label: 'Nodes', value: active_nodes },
    { label: 'Warnings', value: warning_nodes, color: warning_nodes > 0 ? '#f59e0b' : undefined },
    { label: 'Incidents', value: active_incidents, color: active_incidents > 0 ? '#f87171' : undefined },
  ];

  return (
    <section
      aria-label="Overview"
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))',
        gap: '16px',
        marginBottom: '20px',
      }}
    >
      {cards.map((card) => (
        <div key={card.label} className="glass-panel" style={{ padding: '14px 20px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary, #94a3b8)', marginBottom: '6px' }}>
            {card.label}
          </div>
          <div style={{ fontSize: '1.7rem', fontWeight: 700, color: card.color ?? '#fff', minHeight: '2.5rem' }}>
            {card.value}
          </div>
        </div>
      ))}
    </section>
  );
}
