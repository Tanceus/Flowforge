import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import Layout from "../components/Layout";

export default function Executions() {
  const { id } = useParams();
  const [workflow, setWorkflow] = useState(null);
  const [rows, setRows] = useState([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api(`/workflows/${id}`), api(`/workflows/${id}/executions`)])
      .then(([loaded, executions]) => {
        setWorkflow(loaded);
        setRows(executions);
      })
      .catch((err) => setError(err.message));
  }, [id]);

  return (
    <Layout>
      <div className="page-head">
        <div>
          <p className="eyebrow">History</p>
          <h1>{workflow?.name || "Executions"}</h1>
        </div>
        <Link className="button" to={`/workflows/${id}`}>Back to editor</Link>
      </div>
      {error && <p className="form-error">{error}</p>}
      {rows.length === 0 ? (
        <div className="empty"><h2>No runs yet</h2><p>Execute the workflow from the editor to record a run.</p></div>
      ) : (
        <table className="history">
          <thead>
            <tr><th>Status</th><th>Trigger</th><th>Started</th><th>Error</th><th></th></tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td><span className={`badge ${row.status}`}>{row.status}</span></td>
                <td>{row.trigger}</td>
                <td>{formatTime(row.started_at || row.created_at)}</td>
                <td className="error-cell">{row.error || ""}</td>
                <td><Link to={`/executions/${row.id}`}>Open</Link></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Layout>
  );
}

export function formatTime(value) {
  if (!value) return "—";
  return new Date(value).toLocaleString();
}
