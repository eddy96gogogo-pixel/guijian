import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import HomePage from "./pages/HomePage";
import NotesPage from "./pages/NotesPage";
import TodosPage from "./pages/TodosPage";
import ChatPage from "./pages/ChatPage";
import DraftsPage from "./pages/DraftsPage";
import ApprovalsPage from "./pages/ApprovalsPage";
import BriefPage from "./pages/BriefPage";
import SettingsPage from "./pages/SettingsPage";
import AboutPage from "./pages/AboutPage";
import OnboardingPage from "./pages/OnboardingPage";

export default function App() {
  return (
    <Routes>
      <Route path="/onboarding" element={<OnboardingPage />} />
      <Route element={<Layout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/notes" element={<NotesPage />} />
        <Route path="/notes/:noteId" element={<NotesPage />} />
        <Route path="/todos" element={<TodosPage />} />
        <Route path="/ask" element={<ChatPage />} />
        <Route path="/drafts" element={<DraftsPage />} />
        <Route path="/approvals" element={<ApprovalsPage />} />
        <Route path="/brief" element={<BriefPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/about" element={<AboutPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
