import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  addEdge,
  useEdgesState,
  useNodesState,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api, clearSession, currentUser, uid } from "../api";
import ConfigPanel from "../components/ConfigPanel";
import FlowNode, { DEFAULT_CONFIG, NODE_LABELS } from "../components/FlowNode";
import { Brand } from "./Login";

const nodeTypes = { flowNode: FlowNode };
const PALETTE = Object.keys(NODE_LABELS);

export default function Editor() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [name, setName] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [status, setStatus] = useState("Ready");
  const [error, setError] = useState("");
  const [secret, setSecret] = useState("");
  const [runOpen, setRunOpen] = useState(false);
  const [payload, setPayload] = useState('{\n  "status": "paid",\n  "amount": 42,\n  "email": "ada@example.com"\n}');

  const selected = nodes.find((node) => node.id === selectedId) || null;

  useEffect(() => {
    api(`/workflows/${id}`)
      .then((workflow) => {
        setName(workflow.name);
        setSecret(workflow.webhook_secret);
        setNodes(workflow.nodes.map(toFlowNode));
        setEdges(workflow.edges.map(toFlowEdge));
      })
      .catch((err) => {
        if (err.message === "Not authenticated" || err.message === "Invalid token") {
          clearSession();
          navigate("/login");
          return;
        }
        setError(err.message);
      });
  }, [id, navigate, setEdges, setNodes]);

  const onConnect = useCallback((connection) => {
    setEdges((current) => addEdge({ ...connection, id: uid() }, current));
  }, [setEdges]);

  function addNode(type) {
    const nodeId = uid();
    const offset = nodes.length * 24;
    setNodes((current) => [
      ...current,
      {
        id: nodeId,
        type: "flowNode",
        position: { x: 80 + offset, y: 40 + offset },
        data: { label: NODE_LABELS[type], nodeType: type, config: structuredClone(DEFAULT_CONFIG[type]) },
      },
    ]);
    setSelectedId(nodeId);
  }

  function loadExample() {
    const webhook = uid();
    const condition = uid();
    const transform = uid();
    const save = uid();
    const accepted = uid();
    const rejected = uid();
    setNodes([
      flow(webhook, "webhook", "Webhook", {}, 80, 20),
      flow(condition, "condition", "Paid?", { field: "status", operator: "equals", value: "paid" }, 80, 160),
      flow(transform, "transform", "Map fields", {
        mappings: [
          { op: "rename", from: "amount", to: "total" },
          { op: "set", field: "tier", value: "priority" },
          { op: "remove", field: "email" },
        ],
      }, 80, 320),
      flow(save, "save_data", "Store", {}, 80, 480),
      flow(accepted, "response", "Accepted", {}, 80, 640),
      flow(rejected, "response", "Rejected", {}, 360, 320),
    ]);
    setEdges([
      edge(webhook, condition),
      edge(condition, transform, "true"),
      edge(transform, save),
      edge(save, accepted),
      edge(condition, rejected, "false"),
    ]);
    setSelectedId(condition);
    setStatus("Example loaded. Save it before running.");
  }

  async function save() {
    setError("");
    setStatus("Saving...");
    try {
      const saved = await api(`/workflows/${id}`, {
        method: "PUT",
        body: JSON.stringify({
          name,
          nodes: nodes.map(fromFlowNode),
          edges: edges.map(fromFlowEdge),
        }),
      });
      setSecret(saved.webhook_secret);
      setStatus("Saved");
      return true;
    } catch (err) {
      setStatus("Save failed");
      setError(err.message);
      return false;
    }
  }

  async function run() {
    let input;
    try {
      input = JSON.parse(payload);
    } catch {
      setError("Run payload must be valid JSON.");
      return;
    }
    if (!input || Array.isArray(input) || typeof input !== "object") {
      setError("Run payload must be a JSON object.");
      return;
    }
    setError("");
    setStatus("Running...");
    setRunOpen(false);
    try {
      const saved = await save();
      if (!saved) return;
      const execution = await api(`/workflows/${id}/execute`, {
        method: "POST",
        body: JSON.stringify({ input }),
      });
      navigate(`/executions/${execution.id}`);
    } catch (err) {
      setStatus("Run failed");
      setError(err.message);
    }
  }

  const user = currentUser();
  const memoTypes = useMemo(() => nodeTypes, []);

  return (
    <div className="editor">
      <header className="editor-bar">
        <Link to="/" className="brand-link"><Brand /></Link>
        <input className="name-input" value={name} onChange={(event) => setName(event.target.value)} aria-label="Workflow name" />
        <span className={`status-pill ${status.toLowerCase().includes("fail") ? "bad" : ""}`}>{status}</span>
        <div className="topbar-actions">
          <Link className="button" to={`/workflows/${id}/executions`}>History</Link>
          <button className="ghost" type="button" onClick={loadExample}>Load example</button>
          <button className="ghost" type="button" onClick={save}>Save</button>
          <button className="primary" type="button" onClick={() => setRunOpen(true)}>Run</button>
          <span className="user-email">{user?.email}</span>
        </div>
      </header>
      {error && <div className="banner">{error}</div>}
      <div className="editor-body">
        <aside className="palette">
          <p className="eyebrow">Add a node</p>
          {PALETTE.map((type) => (
            <button key={type} type="button" className={`palette-item type-${type}`} onClick={() => addNode(type)}>
              {NODE_LABELS[type]}
            </button>
          ))}
          <p className="hint">Click a node type to drop it on the canvas. Drag from the bottom handle to connect it.</p>
          {secret && (
            <div className="secret-box">
              <span>Webhook token</span>
              <code>{secret}</code>
            </div>
          )}
        </aside>
        <div className="canvas-wrap">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            nodeTypes={memoTypes}
            onNodeClick={(_, node) => setSelectedId(node.id)}
            onPaneClick={() => setSelectedId(null)}
            fitView
            deleteKeyCode={["Backspace", "Delete"]}
            defaultEdgeOptions={{ type: "smoothstep" }}
          >
            <Background gap={18} />
            <MiniMap pannable zoomable />
            <Controls />
          </ReactFlow>
        </div>
        <ConfigPanel
          node={selected}
          onRename={(label) => setNodes((current) => current.map((node) => node.id === selectedId ? { ...node, data: { ...node.data, label } } : node))}
          onChange={(config) => setNodes((current) => current.map((node) => node.id === selectedId ? { ...node, data: { ...node.data, config } } : node))}
          onDelete={() => {
            setNodes((current) => current.filter((node) => node.id !== selectedId));
            setEdges((current) => current.filter((edge) => edge.source !== selectedId && edge.target !== selectedId));
            setSelectedId(null);
          }}
        />
      </div>
      {runOpen && (
        <div className="modal-back" onClick={() => setRunOpen(false)}>
          <div className="modal" onClick={(event) => event.stopPropagation()}>
            <h2>Run workflow</h2>
            <p className="muted">This JSON object is the Webhook input. The graph is saved first.</p>
            <textarea rows={8} value={payload} onChange={(event) => setPayload(event.target.value)} />
            <div className="modal-actions">
              <button className="ghost" type="button" onClick={() => setRunOpen(false)}>Cancel</button>
              <button className="primary" type="button" onClick={run}>Execute</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function flow(id, type, label, config, x, y) {
  return { id, type: "flowNode", position: { x, y }, data: { label, nodeType: type, config } };
}

function edge(source, target, sourceHandle) {
  return { id: uid(), source, target, sourceHandle: sourceHandle || null };
}

function toFlowNode(node) {
  return {
    id: node.id,
    type: "flowNode",
    position: { x: node.position_x, y: node.position_y },
    data: { label: node.name, nodeType: node.type, config: node.config || {} },
  };
}

function toFlowEdge(edge) {
  return {
    id: edge.id,
    source: edge.source_node_id,
    target: edge.target_node_id,
    sourceHandle: edge.source_handle || null,
  };
}

function fromFlowNode(node) {
  const config = { ...(node.data.config || {}) };
  delete config.bodyText;
  return {
    id: node.id,
    type: node.data.nodeType,
    name: node.data.label || NODE_LABELS[node.data.nodeType],
    config,
    position_x: node.position.x,
    position_y: node.position.y,
  };
}

function fromFlowEdge(edge) {
  return {
    source_node_id: edge.source,
    target_node_id: edge.target,
    source_handle: edge.sourceHandle || "",
  };
}
