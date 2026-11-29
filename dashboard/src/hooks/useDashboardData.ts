'use client';

import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  MineNode,
  Telemetry,
  RiskPoint,
  Incident,
  SystemStatus,
  AlertExplanation,
  NodeStatus,
} from '@/types';
import {
  DEMO_SYSTEM_STATUS,
  DEMO_NODES,
  DEMO_RISK_TRAJECTORIES,
  DEMO_INCIDENTS,
  DEMO_EXPLANATIONS,
  DEFAULT_EXPLANATION,
} from '@/lib/mock-data';
import {
  getSystemStatus,
  getNodes,
  getRisks,
  getIncidents,
  getAlertExplanation,
  getSimulatedNodes,
  SimulatedNode,
} from '@/lib/api';
import { SubsenseWebSocketClient, SubsenseStreamEvent, BackendAlertEvent } from '@/lib/websocket';

export interface UseDashboardDataReturn {
  // System Status & Connection State
  systemStatus: SystemStatus;
  isDemoMode: boolean;
  currentTime: string;
  wsStatus: 'connected' | 'connecting' | 'disconnected';
  isLiveConnected: boolean;

  // Nodes & Selection
  nodes: Record<string, MineNode>;
  nodeList: MineNode[];
  selectedNodeId: string;
  selectedNode: MineNode;
  setSelectedNodeId: (id: string) => void;

  // Selected Node Telemetry
  selectedTelemetry: Telemetry;

  // Risk Trajectory
  riskTrajectory: RiskPoint[];
  currentRisk: number;
  riskTrend: 'STABLE' | 'ESCALATING' | 'DECREASING' | 'PERSISTENT' | 'UNKNOWN';

  // Incidents & Explanations
  incidents: Incident[];
  explanation: AlertExplanation;

  // Control Actions
  refreshData: () => Promise<void>;
  toggleDemoMode: () => void;
}

const EMPTY_NODE: MineNode = {
  node_id: 'NO DATA',
  zone_id: '--',
  status: 'UNKNOWN',
  risk_score: 0,
  trend: 'UNKNOWN',
  position: { x: 50, y: 50 },
  tilt_x: 0,
  tilt_y: 0,
  vibration: 0,
  anomaly_score: 0,
  last_updated: '--',
};

const EMPTY_EXPLANATION: AlertExplanation = {
  node_id: '',
  risk_score: 0,
  trend: 'UNKNOWN',
  status: 'UNKNOWN',
  title: 'No risk assessment available',
  reasons: [],
};

const OFFLINE_SYSTEM_STATUS: SystemStatus = {
  mode: 'OFFLINE',
  last_hardware_seen: null,
  last_simulator_seen: null,
  overall_mine_status: 'UNKNOWN',
  active_nodes: 0,
  total_nodes: 0,
  warning_nodes: 0,
  active_incidents: 0,
  system_health_percent: 0,
  mqtt_status: 'DISCONNECTED',
  backend_status: 'OFFLINE',
  db_status: 'OFFLINE',
  is_demo_mode: false,
  last_updated: '',
};

function simulatedNodeToMineNode(node: SimulatedNode): MineNode {
  const trend =
    node.trend === 'ESCALATING' ||
    node.trend === 'DECREASING' ||
    node.trend === 'PERSISTENT' ||
    node.trend === 'STABLE'
      ? node.trend
      : 'STABLE';
  return {
    node_id: node.node_id,
    zone_id: node.zone_id,
    status: node.risk_state,
    risk_score: node.risk_score,
    trend,
    position: { x: node.lon, y: node.lat },
    lat: node.lat,
    lon: node.lon,
    mine_name: node.mine_name,
    mine_type: node.mine_type,
    tilt_x: node.tilt_x_deg,
    tilt_y: node.tilt_y_deg,
    vibration: node.vibration,
    anomaly_score: node.anomaly_score,
    ai_class: node.ai_class,
    class_id: node.class_id,
    confidence: node.confidence,
    accel_peak: node.accel_peak,
    precursor_stage: node.precursor_stage,
    scenario: node.scenario,
    last_updated: node.last_updated,
    trajectory: node.trajectory,
  };
}

function simulationIncidents(nodes: MineNode[]): Incident[] {
  return nodes
    .filter(
      (node) =>
        node.ai_class === 'SUBSIDENCE_PROGRESSIVE' ||
        node.ai_class === 'AMBIGUOUS_REVIEW',
    )
    .map((node) => ({
      id: `${node.node_id}-${node.last_updated}`,
      node_id: node.node_id,
      zone_id: node.zone_id,
      severity:
        node.status === 'DANGER'
          ? 'CRITICAL'
          : node.status === 'WARNING'
            ? 'WARNING'
            : 'LOW',
      status: 'ACTIVE',
      risk_score: node.risk_score,
      trend: 'PERSISTENT',
      created_at: node.last_updated,
      reason: `${node.ai_class} (${((node.confidence ?? 0) * 100).toFixed(1)}% confidence)`,
    }));
}

export function useDashboardData(): UseDashboardDataReturn {
  const [isDemoMode, setIsDemoMode] = useState(false);
  const [isSimulatedMode, setIsSimulatedMode] = useState(false);
  const [systemStatus, setSystemStatus] = useState<SystemStatus>(OFFLINE_SYSTEM_STATUS);
  const [nodes, setNodes] = useState<Record<string, MineNode>>({});
  const [selectedNodeId, setSelectedNodeId] = useState<string>('N05');
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [riskTrajectory, setRiskTrajectory] = useState<RiskPoint[]>([]);
  const [explanation, setExplanation] = useState<AlertExplanation>(EMPTY_EXPLANATION);
  const [currentTime, setCurrentTime] = useState<string>('');
  const [wsStatus, setWsStatus] = useState<'connected' | 'connecting' | 'disconnected'>('disconnected');

  const wsClientRef = useRef<SubsenseWebSocketClient | null>(null);

  // 1. Real-time clock update (formatted as HH:MM:SS)
  useEffect(() => {
    const updateTime = () => {
      const now = new Date();
      const hours = String(now.getHours()).padStart(2, '0');
      const minutes = String(now.getMinutes()).padStart(2, '0');
      const seconds = String(now.getSeconds()).padStart(2, '0');
      setCurrentTime(`${hours}:${minutes}:${seconds}`);
    };
    updateTime();
    const interval = setInterval(updateTime, 1000);
    return () => clearInterval(interval);
  }, []);

  // 2. Fetch / Sync Data
  const refreshData = useCallback(async () => {
    let backendStatus: SystemStatus | undefined;
    try {
      const statusResponse = await getSystemStatus(false);
      backendStatus = statusResponse.data;
    } catch {
      backendStatus = undefined;
    }

    const simulated =
      isDemoMode ||
      !backendStatus ||
      backendStatus.mode === 'SIMULATED' ||
      backendStatus.mode === 'OFFLINE';
    setIsSimulatedMode(simulated);

    if (simulated) {
      try {
        const simulatedNodes = await getSimulatedNodes();
        const mappedNodes = simulatedNodes.map(simulatedNodeToMineNode);
        const nodeMap = Object.fromEntries(
          mappedNodes.map((node) => [node.node_id, node]),
        );
        const selectedId = nodeMap[selectedNodeId]
          ? selectedNodeId
          : mappedNodes[0]?.node_id ?? selectedNodeId;
        const selected = nodeMap[selectedId];
        const incidentsNow = simulationIncidents(mappedNodes);
        const highestRiskNode = [...mappedNodes].sort(
          (a, b) => b.risk_score - a.risk_score,
        )[0];

        setNodes(nodeMap);
        setSelectedNodeId(selectedId);
        setIncidents(incidentsNow);
        setRiskTrajectory(
          selected?.trajectory?.map((point) => ({
            timestamp: point.timestamp,
            risk_score: point.risk_score,
            status: point.risk_state,
          })) ?? [],
        );
        setExplanation({
          node_id: selected?.node_id ?? '',
          zone_id: selected?.zone_id,
          risk_score: selected?.risk_score ?? 0,
          trend: 'SIMULATED',
          status: selected?.status ?? 'UNKNOWN',
          title: selected?.ai_class ?? 'Simulated classifier output',
          reasons: selected
            ? [
                `${selected.ai_class} at ${((selected.confidence ?? 0) * 100).toFixed(1)}% confidence`,
                `Precursor stage: ${selected.precursor_stage ?? 'NONE'}`,
              ]
            : [],
          metrics_summary: selected
            ? {
                tilt_deviation: `${Math.hypot(selected.tilt_x, selected.tilt_y).toFixed(3)} deg`,
                vibration_level: selected.vibration.toFixed(1),
              }
            : undefined,
        });
        setSystemStatus({
          ...(backendStatus ?? DEMO_SYSTEM_STATUS),
          mode: 'SIMULATED',
          overall_mine_status: highestRiskNode?.status ?? 'UNKNOWN',
          active_nodes: mappedNodes.length,
          total_nodes: mappedNodes.length,
          warning_nodes: mappedNodes.filter((node) => node.status === 'WARNING').length,
          active_incidents: incidentsNow.length,
          system_health_percent: 100,
          mqtt_status: backendStatus?.mqtt_status ?? 'DISCONNECTED',
          backend_status: backendStatus?.backend_status ?? 'OFFLINE',
          db_status: backendStatus?.db_status ?? 'OFFLINE',
          is_demo_mode: true,
          last_updated: new Date().toISOString(),
        });
      } catch {
        const mappedNodes = Object.values(DEMO_NODES);
        const selected = DEMO_NODES[selectedNodeId] ?? mappedNodes[0];
        setNodes(DEMO_NODES);
        setIncidents(DEMO_INCIDENTS);
        setRiskTrajectory(
          DEMO_RISK_TRAJECTORIES[selected?.node_id ?? 'N05'] ??
            DEMO_RISK_TRAJECTORIES.N05,
        );
        setExplanation(
          DEMO_EXPLANATIONS[selected?.node_id ?? 'N05'] ?? DEFAULT_EXPLANATION,
        );
        setSystemStatus({
          ...(backendStatus ?? DEMO_SYSTEM_STATUS),
          mode: 'SIMULATED',
          active_nodes: mappedNodes.length,
          total_nodes: mappedNodes.length,
          system_health_percent: 100,
          mqtt_status: backendStatus?.mqtt_status ?? 'DISCONNECTED',
          backend_status: backendStatus?.backend_status ?? 'OFFLINE',
          db_status: backendStatus?.db_status ?? 'OFFLINE',
          is_demo_mode: true,
          last_updated: new Date().toISOString(),
        });
      }
      return;
    }

    if (!backendStatus) return;
    setSystemStatus({ ...backendStatus, last_updated: new Date().toISOString() });
    try {
      const [nodesRes, incRes, riskRes, expRes] = await Promise.all([
        getNodes(false),
        getIncidents(false),
        getRisks(selectedNodeId, false),
        getAlertExplanation(selectedNodeId, false),
      ]);

      const nodeMap = Object.fromEntries(nodesRes.data.map((node) => [node.node_id, node]));
      setNodes(nodeMap);
      const warningNodes = nodesRes.data.filter((node) => node.status === 'WARNING').length;
      const activeIncidents = incRes.data.filter((incident) => incident.status === 'ACTIVE').length;
      const currentNode = nodesRes.data.find((node) => node.node_id === selectedNodeId);
      const highestRiskNode = [...nodesRes.data].sort((a, b) => b.risk_score - a.risk_score)[0];
      setSystemStatus({
        ...backendStatus,
        active_nodes: nodesRes.data.length,
        total_nodes: nodesRes.data.length,
        warning_nodes: warningNodes,
        active_incidents: activeIncidents,
        overall_mine_status: highestRiskNode?.status ?? 'UNKNOWN',
        last_updated: new Date().toISOString(),
      });
      if (!currentNode && nodesRes.data.length > 0) {
        setSelectedNodeId(nodesRes.data[0].node_id);
      }
      setIncidents(incRes.data);
      setRiskTrajectory(riskRes.data);
      setExplanation(expRes.data);
    } catch (error) {
      console.error('Failed to refresh backend sensor and risk data', error);
    }
  }, [isDemoMode, selectedNodeId]);

  // Poll both the DB-free simulated bridge and live backend data.
  useEffect(() => {
    refreshData();
    const pollTimer = setInterval(refreshData, 3500);
    return () => clearInterval(pollTimer);
  }, [refreshData, isDemoMode]);

  // 3. WebSocket Real-Time Connection
  useEffect(() => {
    if (isSimulatedMode) {
      if (wsClientRef.current) {
        wsClientRef.current.disconnect();
        wsClientRef.current = null;
      }
      setWsStatus('disconnected');
      return;
    }

    const client = new SubsenseWebSocketClient();
    wsClientRef.current = client;

    const unsubStatus = client.onStatusChange((status) => {
      setWsStatus(status);
    });

    const unsubEvents = client.subscribe((event: SubsenseStreamEvent) => {
      // Check if event is an AlertEvent from AlertEngine
      if ('event_id' in event || ('severity' in event && 'risk_score' in event)) {
        const alert = event as BackendAlertEvent;
        const targetNodeId = alert.node_id;

        // 1. Incrementally update node status in nodes map
        setNodes((prev) => {
          const existing = prev[targetNodeId];
          if (!existing) return prev;
          return {
            ...prev,
            [targetNodeId]: {
              ...existing,
              status: (alert.state as NodeStatus) || existing.status,
              risk_score: Math.round(alert.risk_score),
              trend: alert.risk_score > 60 ? 'ESCALATING' : existing.trend,
              last_updated: alert.timestamp ? alert.timestamp.split('T')[1]?.substring(0, 8) || 'NOW' : 'NOW',
            },
          };
        });

        // 2. Incrementally add to incidents list
        setIncidents((prev) => {
          const alreadyExists = prev.some((i) => i.node_id === targetNodeId && i.status === 'ACTIVE');
          if (alreadyExists) return prev;
          const newIncident: Incident = {
            id: alert.event_id || `INC-${Date.now()}`,
            node_id: alert.node_id,
            zone_id: alert.zone_id,
            severity: (alert.severity?.toUpperCase() as 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL' | 'WARNING') || 'WARNING',
            status: 'ACTIVE',
            risk_score: Math.round(alert.risk_score),
            trend: alert.risk_score > 60 ? 'ESCALATING' : 'PERSISTENT',
            created_at: alert.timestamp ? alert.timestamp.split('T')[1]?.substring(0, 8) || 'NOW' : 'NOW',
            reason: alert.reason || 'Geotechnical anomaly detected',
            affected_nodes: alert.affected_nodes,
          };
          return [newIncident, ...prev];
        });

        // 3. If the event is for the currently selected node, update current risk & trajectory
        if (targetNodeId === selectedNodeId) {
          setRiskTrajectory((prev) => [
            ...prev.slice(-14),
            {
              timestamp: alert.timestamp ? alert.timestamp.split('T')[1]?.substring(0, 8) || 'NOW' : 'NOW',
              risk_score: Math.round(alert.risk_score),
              status:
                alert.state === 'SAFE' || alert.state === 'WARNING' || alert.state === 'DANGER'
                  ? alert.state
                  : undefined,
            },
          ]);

          if (alert.reason) {
            setExplanation((prev) => ({
              ...prev,
              risk_score: Math.round(alert.risk_score),
              status: alert.state || prev.status,
              trend: 'ESCALATING',
              reasons: alert.reason ? [alert.reason, ...prev.reasons.slice(0, 3)] : prev.reasons,
            }));
          }
        }
      } else if ('event' in event && event.event === 'risk_update') {
        const targetNodeId = event.node_id;
        setNodes((prev) => {
          const existing = prev[targetNodeId];
          if (!existing) return prev;
          return {
            ...prev,
            [targetNodeId]: {
              ...existing,
              status: (event.state as NodeStatus) || existing.status,
              risk_score: Math.round(event.risk_score),
              trend:
                event.trend === 'ESCALATING' ||
                event.trend === 'DECREASING' ||
                event.trend === 'PERSISTENT' ||
                event.trend === 'STABLE'
                  ? event.trend
                  : existing.trend,
            },
          };
        });
      }
    });

    client.connect();

    return () => {
      unsubStatus();
      unsubEvents();
      client.disconnect();
    };
  }, [isSimulatedMode, selectedNodeId]);

  const toggleDemoMode = useCallback(() => {
    setIsDemoMode((prev) => !prev);
  }, []);

  // Current selected node
  const selectedNode = useMemo(() => {
    return nodes[selectedNodeId] || (isDemoMode ? DEMO_NODES[selectedNodeId] || DEMO_NODES.N05 : EMPTY_NODE);
  }, [isDemoMode, nodes, selectedNodeId]);

  // Selected node telemetry
  const selectedTelemetry: Telemetry = useMemo(() => {
    return {
      node_id: selectedNode.node_id,
      zone_id: selectedNode.zone_id,
      timestamp: selectedNode.last_updated || currentTime,
      tilt_x: selectedNode.tilt_x,
      tilt_y: selectedNode.tilt_y,
      tilt_magnitude: Number(Math.hypot(selectedNode.tilt_x, selectedNode.tilt_y).toFixed(2)),
      vibration: selectedNode.vibration,
      anomaly: selectedNode.anomaly_score,
      ai_class: selectedNode.ai_class,
      confidence: selectedNode.confidence,
      accel_peak: selectedNode.accel_peak,
      accel_x: undefined,
      accel_y: undefined,
      accel_z: undefined,
    };
  }, [selectedNode, currentTime]);

  const currentRisk = selectedNode.risk_score;
  const riskTrend = selectedNode.trend;
  const nodeList = useMemo(() => Object.values(nodes), [nodes]);
  const isLiveConnected =
    systemStatus.mode === 'LIVE' && systemStatus.backend_status === 'ONLINE';

  return {
    systemStatus,
    isDemoMode,
    currentTime,
    wsStatus,
    isLiveConnected,
    nodes,
    nodeList,
    selectedNodeId,
    selectedNode,
    setSelectedNodeId,
    selectedTelemetry,
    riskTrajectory,
    currentRisk,
    riskTrend,
    incidents,
    explanation,
    refreshData,
    toggleDemoMode,
  };
}
