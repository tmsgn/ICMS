import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext";
import { GuideProvider } from "./context/GuideContext";
import { AppShell } from "./components/Layout";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { ForbiddenPage, StaffHomePage, UnauthorizedPage } from "./pages/ErrorPages";
import { ExamSchedulePage } from "./pages/ExamSchedulePage";
import { GenerateVersionsPage } from "./pages/GenerateVersionsPage";
import { LandingPage } from "./pages/LandingPage";
import { LoginPage } from "./pages/LoginPage";
import { PublicExamPage } from "./pages/PublicExamPage";
import { PublicTimetablePage } from "./pages/PublicTimetablePage";
import { TermsImportsPage } from "./pages/TermsImportsPage";
import { TimetableSettingsPage } from "./pages/TimetableSettingsPage";
import { VersionViewerPage } from "./pages/VersionViewerPage";
import { UserRole } from "./api/client";

const TIMETABLE_ROLES: UserRole[] = ["admin", "timetable_officer"];

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/401" element={<UnauthorizedPage />} />
      <Route path="/403" element={<ForbiddenPage />} />
      <Route path="/timetable" element={<PublicTimetablePage />} />
      <Route path="/exams" element={<PublicExamPage />} />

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
              <ExamSchedulePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="timetable/settings"
          element={
            <ProtectedRoute allowedRoles={TIMETABLE_ROLES}>
              <TimetableSettingsPage />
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
      <GuideProvider>
        <AppRoutes />
      </GuideProvider>
    </AuthProvider>
  );
}
