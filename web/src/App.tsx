import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext";
import { AppShell } from "./components/Layout";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { ForbiddenPage, StaffHomePage, UnauthorizedPage } from "./pages/ErrorPages";
import { GenerateVersionsPage } from "./pages/GenerateVersionsPage";
import { LoginPage } from "./pages/LoginPage";
import { TermsImportsPage } from "./pages/TermsImportsPage";
import { VersionViewerPage } from "./pages/VersionViewerPage";
import { UserRole } from "./api/client";

const TIMETABLE_ROLES: UserRole[] = ["admin", "timetable_officer"];

function Placeholder({ title }: { title: string }) {
  return (
    <div className="card">
      <h1 className="page-title">{title}</h1>
    </div>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/timetable" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/401" element={<UnauthorizedPage />} />
      <Route path="/403" element={<ForbiddenPage />} />
      <Route path="/timetable" element={<Placeholder title="Public Timetable" />} />

      <Route
        path="/staff"
        element={
          <ProtectedRoute>
            <AppShell />
          </ProtectedRoute>
        }
      >
        <Route path="home" element={<StaffHomePage />} />
        <Route
          path="timetable/terms"
          element={
            <ProtectedRoute allowedRoles={TIMETABLE_ROLES}>
              <TermsImportsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="timetable/generate"
          element={
            <ProtectedRoute allowedRoles={TIMETABLE_ROLES}>
              <GenerateVersionsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="timetable/versions/:versionId"
          element={
            <ProtectedRoute allowedRoles={TIMETABLE_ROLES}>
              <VersionViewerPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="timetable/exams"
          element={
            <ProtectedRoute allowedRoles={TIMETABLE_ROLES}>
              <Placeholder title="Exam Schedule" />
            </ProtectedRoute>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/timetable" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}
