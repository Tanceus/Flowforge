import { Link, useNavigate } from "react-router-dom";
import { clearSession, currentUser } from "../api";
import { Brand } from "../pages/Login";

export default function Layout({ children, wide = false }) {
  const navigate = useNavigate();
  const user = currentUser();

  function logout() {
    clearSession();
    navigate("/login");
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <Link to="/" className="brand-link"><Brand /></Link>
        <div className="topbar-actions">
          <span className="user-email">{user?.email}</span>
          <button className="ghost" type="button" onClick={logout}>Log out</button>
        </div>
      </header>
      <main className={wide ? "page wide" : "page"}>{children}</main>
    </div>
  );
}
