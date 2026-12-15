'use client';

import { useEffect, useState } from 'react';
import {
  MapContainer,
  Marker,
  Popup,
  TileLayer,
  useMap,
} from 'react-leaflet';
import { divIcon } from 'leaflet';
import type { MineNode } from '@/types/node';
import { classLabel } from '@/lib/labels';

type LocatedMineNode = MineNode & { lat: number; lon: number };

interface LeafletMineMapProps {
  nodes: LocatedMineNode[];
  selectedNodeId: string;
  onSelectNode: (nodeId: string) => void;
}

// Mainland India; the view cannot be dragged away from it.
const INDIA_BOUNDS: [[number, number], [number, number]] = [[7, 68], [33, 92]];

const riskColors: Record<string, string> = {
  SAFE: '#10b981',
  WARNING: '#f59e0b',
  DANGER: '#ef4444',
};

/** Zoom out no further than India fills the frame, however wide the frame is. */
function FitIndia() {
  const map = useMap();
  useEffect(() => {
    const fit = () => {
      map.invalidateSize();
      const zoom = map.getBoundsZoom(INDIA_BOUNDS, true);
      map.setMinZoom(zoom);
      if (map.getZoom() < zoom) map.setView([20, 80], zoom, { animate: false });
    };
    fit();
    map.on('resize', fit);
    return () => {
      map.off('resize', fit);
    };
  }, [map]);
  return null;
}

function markerIcon(node: MineNode, selected: boolean) {
  const color = riskColors[node.status] ?? '#94a3b8';
  const extraClass =
    node.ai_class === 'AMBIGUOUS_REVIEW'
      ? 'is-ambiguous'
      : node.ai_class === 'BLAST_TRANSIENT'
        ? 'is-blast'
        : '';

  return divIcon({
    className: 'subsense-leaflet-icon',
    html: `<span class="subsense-marker-core ${extraClass}${selected ? ' is-selected' : ''}" style="--marker-color:${color}" aria-label="${node.mine_name ?? node.node_id} ${node.status}"></span>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });
}

export function LeafletMineMap({
  nodes,
  selectedNodeId,
  onSelectNode,
}: LeafletMineMapProps) {
  const [tileError, setTileError] = useState(false);

  return (
    <div className="subsense-leaflet-root">
      <MapContainer
        bounds={INDIA_BOUNDS}
        maxBounds={INDIA_BOUNDS}
        maxBoundsViscosity={1}
        zoomSnap={0.25}
        scrollWheelZoom
        className="subsense-leaflet-map"
      >
        <FitIndia />
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          eventHandlers={{ tileerror: () => setTileError(true) }}
        />

        {nodes.map((node) => (
          <Marker
            key={node.node_id}
            position={[node.lat, node.lon]}
            icon={markerIcon(node, node.node_id === selectedNodeId)}
            eventHandlers={{ click: () => onSelectNode(node.node_id) }}
          >
            <Popup>
              <strong>{node.mine_name ?? node.node_id}</strong>
              <br />
              {node.mine_type}
              <br />
              {classLabel(node.ai_class)}
              <br />
              {node.status} · Risk {node.risk_score.toFixed(1)}
            </Popup>
          </Marker>
        ))}
      </MapContainer>
      {tileError && (
        <div className="subsense-map-offline" role="status">
          Map background unavailable. Markers are still shown.
        </div>
      )}
    </div>
  );
}
