import { Navigate, Route, Routes } from "react-router-dom";
import LoginPage from "./pages/Login";
import ChatPage from "./pages/Chat";
import TicketsPage from "./pages/Tickets";
import InternalPage from "./pages/Internal";
import { getSession } from "./lib/api";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to={getSession() ? "/chat" : "/login"} replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/chat" element={<ChatPage />} />
      <Route path="/tickets" element={<TicketsPage />} />
      <Route path="/internal" element={<InternalPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
