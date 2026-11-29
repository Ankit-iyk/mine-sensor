'use client';

import { useState } from 'react';
import {
  MapContainer,
  Marker,
  Popup,
  TileLayer,
  LayersControl,
} from 'react-leaflet';
import { divIcon } from 'leaflet';
import type { MineNode } from '@/types/node';

type LocatedMineNode = MineNode & { lat: number; lon: number };

interface LeafletMineMapProps {
  nodes: LocatedMineNode[];
  selectedNodeId: string;
  onSelectNode: (nodeId: string) => void;
}

const riskColors: Record<string, string> = {
  SAFE: '#10b981',
  WARNING: '#f59e0b',
  DANGER: '#ef4444',
};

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
        center={[22.5, 79.5]}
        zoom={5}
        scrollWheelZoom
        className="subsense-leaflet-map"
      >
        <LayersControl position="topright">
          <LayersControl.BaseLayer checked name="OpenStreetMap streets">
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              eventHandlers={{ tileerror: () => setTileError(true) }}
            />
          </LayersControl.BaseLayer>
          <LayersControl.BaseLayer name="Esri World Imagery">
            <TileLayer
              attribution="Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics"
              url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
              eventHandlers={{ tileerror: () => setTileError(true) }}
            />
          </LayersControl.BaseLayer>
        </LayersControl>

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
              {node.mine_type ?? 'Virtual mine node'}
              <br />
              {node.ai_class ?? 'CLASSIFICATION PENDING'}
              <br />
              {node.status} · Risk {node.risk_score.toFixed(1)}
            </Popup>
          </Marker>
        ))}
      </MapContainer>
      {tileError && (
        <div className="subsense-map-offline" role="status">
          Map tiles are unavailable offline. Simulated node markers remain visible.
        </div>
      )}
    </div>
  );
}
