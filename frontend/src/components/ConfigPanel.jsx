import { NODE_LABELS } from "./FlowNode";

export default function ConfigPanel({ node, onChange, onRename, onDelete }) {
  if (!node) {
    return (
      <aside className="config-panel">
        <h2>Node</h2>
        <p className="muted">Select a node to edit its configuration. Condition nodes expose separate true and false handles.</p>
      </aside>
    );
  }

  const config = node.data.config || {};
  const type = node.data.nodeType;

  function update(next) {
    onChange({ ...config, ...next });
  }

  return (
    <aside className="config-panel">
      <p className="eyebrow">{NODE_LABELS[type]}</p>
      <label>
        Name
        <input value={node.data.label} onChange={(event) => onRename(event.target.value)} />
      </label>
      {type === "webhook" && <p className="hint">This node receives the JSON object you send when the workflow runs.</p>}
      {type === "http_request" && <HttpFields config={config} update={update} />}
      {type === "condition" && <ConditionFields config={config} update={update} />}
      {type === "transform" && <TransformFields config={config} update={update} />}
      {type === "delay" && (
        <label>
          Seconds (0–5)
          <input type="number" min="0" max="5" step="0.1" value={config.seconds ?? 0} onChange={(event) => update({ seconds: Number(event.target.value) })} />
        </label>
      )}
      {type === "save_data" && <p className="hint">Writes the current JSON object to PostgreSQL and passes that same object forward.</p>}
      {type === "response" && <p className="hint">The object arriving here becomes the workflow result. Response nodes are terminal.</p>}
      <button className="ghost danger" type="button" onClick={onDelete}>Remove node</button>
    </aside>
  );
}

function HttpFields({ config, update }) {
  const headers = config.headers || [];
  return (
    <>
      <label>
        Method
        <select value={config.method || "GET"} onChange={(event) => update({ method: event.target.value })}>
          {["GET", "POST", "PUT", "PATCH", "DELETE"].map((method) => <option key={method}>{method}</option>)}
        </select>
      </label>
      <label>
        URL
        <input value={config.url || ""} placeholder="https://example.com/{{id}}" onChange={(event) => update({ url: event.target.value })} />
      </label>
      <label>
        Timeout seconds
        <input type="number" min="1" max="10" value={config.timeout_seconds ?? 5} onChange={(event) => update({ timeout_seconds: Number(event.target.value) })} />
      </label>
      <div className="field-block">
        <div className="field-head"><span>Headers</span><button type="button" className="textish" onClick={() => update({ headers: [...headers, { key: "", value: "" }] })}>Add</button></div>
        {headers.map((header, index) => (
          <div className="pair" key={index}>
            <input placeholder="Name" value={header.key} onChange={(event) => update({ headers: replace(headers, index, { ...header, key: event.target.value }) })} />
            <input placeholder="Value" value={header.value} onChange={(event) => update({ headers: replace(headers, index, { ...header, value: event.target.value }) })} />
          </div>
        ))}
      </div>
      <label>
        JSON body
        <textarea rows={5} value={config.bodyText ?? (config.body ? JSON.stringify(config.body, null, 2) : "")} onChange={(event) => update({ bodyText: event.target.value, body: parseJson(event.target.value) })} />
      </label>
      <p className="hint">Use {"{{field}}"} to insert a value from the incoming object. Private network addresses are blocked.</p>
    </>
  );
}

function ConditionFields({ config, update }) {
  return (
    <>
      <label>
        Field path
        <input value={config.field || ""} placeholder="status" onChange={(event) => update({ field: event.target.value })} />
      </label>
      <label>
        Operator
        <select value={config.operator || "equals"} onChange={(event) => update({ operator: event.target.value })}>
          <option value="equals">equals</option>
          <option value="not_equals">not equals</option>
          <option value="contains">contains</option>
          <option value="greater_than">greater than</option>
          <option value="less_than">less than</option>
        </select>
      </label>
      <label>
        Value
        <input value={config.value ?? ""} onChange={(event) => update({ value: event.target.value })} />
      </label>
    </>
  );
}

function TransformFields({ config, update }) {
  const mappings = config.mappings || [];
  function setMappings(next) {
    update({ mappings: next });
  }
  return (
    <div className="field-block">
      <div className="field-head">
        <span>Mappings</span>
        <button type="button" className="textish" onClick={() => setMappings([...mappings, { op: "set", field: "", value: "" }])}>Add</button>
      </div>
      {mappings.map((mapping, index) => (
        <div className="mapping" key={index}>
          <select value={mapping.op} onChange={(event) => setMappings(replace(mappings, index, { op: event.target.value }))}>
            <option value="set">set</option>
            <option value="rename">rename</option>
            <option value="remove">remove</option>
          </select>
          {mapping.op === "rename" ? (
            <>
              <input placeholder="from" value={mapping.from || ""} onChange={(event) => setMappings(replace(mappings, index, { ...mapping, from: event.target.value }))} />
              <input placeholder="to" value={mapping.to || ""} onChange={(event) => setMappings(replace(mappings, index, { ...mapping, to: event.target.value }))} />
            </>
          ) : mapping.op === "remove" ? (
            <input placeholder="field" value={mapping.field || ""} onChange={(event) => setMappings(replace(mappings, index, { ...mapping, field: event.target.value }))} />
          ) : (
            <>
              <input placeholder="field" value={mapping.field || ""} onChange={(event) => setMappings(replace(mappings, index, { ...mapping, field: event.target.value }))} />
              <input placeholder="value or {{field}}" value={mapping.value || ""} onChange={(event) => setMappings(replace(mappings, index, { ...mapping, value: event.target.value }))} />
            </>
          )}
        </div>
      ))}
    </div>
  );
}

function replace(list, index, value) {
  return list.map((item, itemIndex) => (itemIndex === index ? value : item));
}

function parseJson(text) {
  if (!text.trim()) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
