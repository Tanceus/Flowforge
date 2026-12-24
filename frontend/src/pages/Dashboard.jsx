import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api";
import Layout from "../components/Layout";

export default function Dashboard() {
  const navigate = useNavigate();
  const [workflows, setWorkflows] = useState([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setWorkflows(await api("/workflows"));
  }

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, []);

  async function createWorkflow(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const created = await api("/workflows", {
        method: "POST",
        body: JSON.stringify({ name, description }),
      });
      navigate(`/workflows/${created.id}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(workflow) {
    if (!window.confirm(`Delete "${workflow.name}"? Execution history for this workflow will be removed.`)) return;
    setError("");
    try {
      await api(`/workflows/${workflow.id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <Layout>
      <div className="page-head">
        <div>
          <p className="eyebrow">Dashboard</p>
          <h1>Your workflows</h1>
        </div>
      </div>
      <form className="create-bar" onSubmit={createWorkflow}>
        <input value={name} onChange={(event) => setName(event.target.value)} placeholder="Workflow name" required />
        <input value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Short description" />
        <button className="primary" type="submit" disabled={busy}>New workflow</button>
      </form>
      {error && <p className="form-error">{error}</p>}
      {workflows.length === 0 ? (
        <div className="empty">
          <h2>Nothing forged yet</h2>
          <p>Create a workflow, drop a Webhook on the canvas, and connect the rest of the path.</p>
        </div>
      ) : (
        <ul className="workflow-list">
          {workflows.map((workflow) => (
            <li key={workflow.id}>
              <div>
                <h2>{workflow.name}</h2>
                <p>{workflow.description || "No description"}</p>
                <span className="meta">{workflow.node_count} nodes</span>
              </div>
              <div className="row-actions">
                <Link className="button" to={`/workflows/${workflow.id}`}>Edit</Link>
                <Link className="button" to={`/workflows/${workflow.id}/executions`}>History</Link>
                <button className="ghost danger" type="button" onClick={() => remove(workflow)}>Delete</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Layout>
  );
}
