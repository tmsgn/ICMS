import React from "react";
import { Navigate, useLocation } from "react-router-dom";
import { UserRole } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { ForbiddenPage } from "../pages/ErrorPages";

interface ProtectedRouteProps {
  allowedRoles?: UserRole[];
  children: React.ReactNode;
}

export function ProtectedRoute({ allowedRoles, children }: ProtectedRouteProps) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="content">
        <div className="card">Checking session...</div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return <ForbiddenPage requiredRoles={allowedRoles} currentRole={user.role} />;
  }

  return <>{children}</>;
}
