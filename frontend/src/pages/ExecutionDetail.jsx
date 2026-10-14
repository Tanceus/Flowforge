import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import Layout from "../components/Layout";
import { formatTime } from "./Executions";

export default function ExecutionDetail() {
  const { id } = useParams();
  const [execution, setExecution] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    async function load() {
      try {
        const data = await api(`/executions/${id}`);
        if (stopped) return;
        setExecution(data);
        if (data.status === "pending" || data.status === "running") {
          setTimeout(load, 600);
        }
      } catch (err) {
        if (!stopped) setError(err.message);
      }
    }
    load();
    return () => {
      stopped = true;
    };
  }, [id]);

  if (error) {
    return <Layout><p className="form-error">{error}</p></Layout>;
  }
  if (!execution) {
    return <Layout><p className="muted">Loading execution...</p></Layout>;
  }

  return (
    <Layout>
      <div className="page-head">
        <div>
          <p className="eyebrow">Execution</p>
          <h1><span className={`badge ${execution.status}`}>{execution.status}</span></h1>
          <p className="meta">{execution.trigger} · {formatTime(execution.started_at)}</p>
        </div>
        <Link className="button" to={`/workflows/${execution.workflow_id}/executions`}>All runs</Link>
      </div>
      {execution.error && <div className="banner">{execution.error}</div>}
      <div className="split">
        <section>
          <h2>Input</h2>
          <pre>{JSON.stringify(execution.input_data, null, 2)}</pre>
        </section>
        <section>
          <h2>Output</h2>
          <pre>{JSON.stringify(execution.output_data, null, 2)}</pre>
        </section>
      </div>
      <h2>Nodes</h2>
      <ol className="timeline">
        {execution.node_executions.map((node) => (
          <li key={node.id} className={node.status}>
            <div className="timeline-head">
              <strong>{node.step_index}. {node.node_name}</strong>
              <span>{node.node_type}</span>
              <span className={`badge ${node.status}`}>{node.status}</span>
            </div>
            {node.error && <p className="form-error">{node.error}</p>}
            <div className="split">
              <pre>{JSON.stringify(node.input_data, null, 2)}</pre>
              <pre>{JSON.stringify(node.output_data, null, 2)}</pre>
            </div>
          </li>
        ))}
      </ol>
    </Layout>
  );
}
