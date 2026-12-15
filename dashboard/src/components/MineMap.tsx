'use client';

import dynamic from 'next/dynamic';
import { MineNode } from '@/types/node';
import { Layers, MapPin } from 'lucide-react';
import { classLabel } from '@/lib/labels';
import { SITE_REFERENCES } from '@/lib/site-reference';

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
        Loading map…
      </div>
    ),
  },
);

export function MineMap({ nodes, selectedNodeId, onSelectNode }: MineMapProps) {
  const nodeList = Object.values(nodes);
  const selectedNode = nodes[selectedNodeId] || nodeList[0];
  const reference = SITE_REFERENCES[selectedNode?.mine_name ?? ''];

  return (
    <div className="glass-panel subsense-map-panel">
      <div className="subsense-map-heading">
        <div className="subsense-map-title">
          <Layers size={18} color="var(--color-cyan, #06b6d4)" />
          <h2>MINING REGIONS · INDIA</h2>
        </div>
      </div>

      <div className="subsense-map-frame">
        <LeafletMineMap
          nodes={nodeList.filter(hasCoordinates)}
          selectedNodeId={selectedNodeId}
          onSelectNode={onSelectNode}
        />
      </div>

      {selectedNode && (
        <div className="subsense-map-selected">
          <MapPin size={14} color="var(--color-cyan, #06b6d4)" />
          <strong>{selectedNode.mine_name ?? selectedNode.node_id}</strong>
          <span>{classLabel(selectedNode.ai_class) || selectedNode.status}</span>
          <span>Risk {selectedNode.risk_score.toFixed(1)}</span>
          {reference && (
            <a href={reference.url} target="_blank" rel="noreferrer">
              {reference.text}
            </a>
          )}
        </div>
      )}
    </div>
  );
}
