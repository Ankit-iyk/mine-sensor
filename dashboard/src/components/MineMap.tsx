'use client';

import dynamic from 'next/dynamic';
import { MineNode } from '@/types/node';
import { Layers, MapPin } from 'lucide-react';

interface MineMapProps {
  nodes: Record<string, MineNode>;
  selectedNodeId: string;
  onSelectNode: (nodeId: string) => void;
}

type LocatedMineNode = MineNode & { lat: number; lon: number };

function hasCoordinates(node: MineNode): node is LocatedMineNode {
  return typeof node.lat === 'number' && typeof node.lon === 'number';
}

const LeafletMineMap = dynamic(
  () => import('@/components/LeafletMineMap').then((module) => module.LeafletMineMap),
  {
    ssr: false,
    loading: () => (
      <div className="subsense-map-loading" role="status">
        Loading interactive map…
      </div>
    ),
  },
);

export function MineMap({ nodes, selectedNodeId, onSelectNode }: MineMapProps) {
  const nodeList = Object.values(nodes);
  const selectedNode = nodes[selectedNodeId] || nodeList[0];

  return (
    <div className="glass-panel subsense-map-panel">
      <div className="subsense-map-heading">
        <div className="subsense-map-title">
          <Layers size={18} color="var(--color-cyan, #06b6d4)" />
          <h2>MINE MONITORING MAP</h2>
        </div>
        <span className="subsense-map-coordinate">INDIA · VIRTUAL NODES</span>
      </div>

      <div className="subsense-map-frame">
        <LeafletMineMap
          nodes={nodeList.filter(hasCoordinates)}
          selectedNodeId={selectedNodeId}
          onSelectNode={onSelectNode}
        />
      </div>

      <p className="subsense-map-caption">
        Demonstration overlay — not live sensor data from these sites
      </p>

      {selectedNode && (
        <div className="subsense-map-selected">
          <MapPin size={14} color="var(--color-cyan, #06b6d4)" />
          <strong>{selectedNode.mine_name ?? selectedNode.node_id}</strong>
          <span>{selectedNode.ai_class ?? selectedNode.status}</span>
          <span>Risk {selectedNode.risk_score.toFixed(1)}</span>
        </div>
      )}
    </div>
  );
}
