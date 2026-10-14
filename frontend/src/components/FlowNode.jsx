import { Handle, Position } from "@xyflow/react";

const LABELS = {
  webhook: "Webhook",
  http_request: "HTTP Request",
  condition: "Condition",
  transform: "Transform",
  delay: "Delay",
  save_data: "Save Data",
  response: "Response",
};

export default function FlowNode({ data, selected }) {
  const type = data.nodeType;
  return (
    <div className={`ff-node type-${type} ${selected ? "selected" : ""}`}>
      {type !== "webhook" && <Handle type="target" position={Position.Top} />}
      <div className="ff-node-kicker">{LABELS[type] || type}</div>
      <div className="ff-node-title">{data.label}</div>
      {type === "condition" ? (
        <>
          <Handle id="true" type="source" position={Position.Bottom} style={{ left: "30%" }} />
          <Handle id="false" type="source" position={Position.Bottom} style={{ left: "70%" }} />
          <div className="handle-labels"><span>true</span><span>false</span></div>
        </>
      ) : type !== "response" ? (
        <Handle type="source" position={Position.Bottom} />
      ) : null}
    </div>
  );
}

export const NODE_LABELS = LABELS;

export const DEFAULT_CONFIG = {
  webhook: {},
  http_request: { method: "GET", url: "", headers: [], body: null, timeout_seconds: 5 },
  condition: { field: "", operator: "equals", value: "" },
  transform: { mappings: [] },
  delay: { seconds: 1 },
  save_data: {},
  response: {},
};
