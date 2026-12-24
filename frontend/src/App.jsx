import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router";
import { getToken, onSessionExpired } from "./api";
import Dashboard from "./pages/Dashboard";
import Editor from "./pages/Editor";
import ExecutionDetail from "./pages/ExecutionDetail";
import Executions from "./pages/Executions";
import Login from "./pages/Login";
import Register from "./pages/Register";

function RequireAuth({ children }) {
  const location = useLocation();
  if (!getToken()) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return children;
}

export default function App() {
  const navigate = useNavigate();

  useEffect(() => {
    onSessionExpired(() => navigate("/login", { replace: true }));
  }, [navigate]);

  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/" element={<RequireAuth><Dashboard /></RequireAuth>} />
      <Route path="/workflows/:id" element={<RequireAuth><Editor /></RequireAuth>} />
      <Route path="/workflows/:id/executions" element={<RequireAuth><Executions /></RequireAuth>} />
      <Route path="/executions/:id" element={<RequireAuth><ExecutionDetail /></RequireAuth>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
