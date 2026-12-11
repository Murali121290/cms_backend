export const uiPaths = {
  root: "/",
  login: "/login",
  register: "/register",
  dashboard: "/dashboard",
  adminDashboard: "/admin",
  adminUsers: "/admin/users",
  settings: "/settings",
  projects: "/projects",
  projectCreate: "/projects/create",
  projectDetail: (projectId: number | string) => `/projects/${projectId}`,
  chapterDetail: (projectId: number | string, chapterId: number | string) =>
    `/projects/${projectId}/chapters/${chapterId}`,
  technicalReview: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/technical-review`
    : `/projects/${projectId}/chapters/${chapterId}/technical-review`,
  technicalEditor: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/technical-editor`
    : `/projects/${projectId}/chapters/${chapterId}/technical-editor`,
  structuringReview: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/structuring-review`
    : `/projects/${projectId}/chapters/${chapterId}/structuring-review`,
  referenceReview: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/reference-review`
    : `/projects/${projectId}/chapters/${chapterId}/reference-review`,
  languageReview: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/language-review`
    : `/projects/${projectId}/chapters/${chapterId}/language-review`,

  unifiedReview: (
    projectId: number | string,
    chapterId: number | string,
    fileId: number | string,
  ) => `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/unified-review`,
  fileEditor: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/edit`
    : `/projects/${projectId}/chapters/${chapterId}/edit`,
  docxEditor: (
    projectId: number | string,
    chapterId: number | string,
    fileId?: number | string,
  ) => fileId
    ? `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/wysiwyg`
    : `/projects/${projectId}/chapters/${chapterId}/wysiwyg`,
  projectEditorial: (projectId: number | string, tab?: 'stylesheets' | 'rules' | 'terms' | 'ce-support') =>
    `/projects/${projectId}/editorial${tab ? `?tab=${tab}` : ''}`,
  projectStylesheets: (projectId: number | string) =>
    `/projects/${projectId}/editorial?tab=stylesheets`,
  projectRules: (projectId: number | string) =>
    `/projects/${projectId}/editorial?tab=rules`,
  projectTermLists: (projectId: number | string) =>
    `/projects/${projectId}/editorial?tab=terms`,
  projectCeSupport: (projectId: number | string) =>
    `/projects/${projectId}/editorial?tab=ce-support`,
  termLibrary: () => '/settings/term-lists',
  // Client-scoped pages (breadcrumb / hyperlink targets).
  clientProjects: (clientId: number | string) => `/clients/${clientId}/projects`,
  clientProject: (clientId: number | string | null | undefined, projectId: number | string) =>
    clientId != null && clientId !== '' ? `/clients/${clientId}/projects/${projectId}` : `/projects/${projectId}`,
  clientChapter: (clientId: number | string | null | undefined, projectId: number | string, chapterId: number | string) =>
    clientId != null && clientId !== ''
      ? `/clients/${clientId}/projects/${projectId}/chapters/${chapterId}`
      : `/projects/${projectId}/chapters/${chapterId}`,
  workspaceStage: (stage: string) => `/workspace?stage=${encodeURIComponent(stage)}`,
} as const;

export const ssrPaths = {
  login: "/login",
  adminDashboard: "/admin",
  adminUsers: "/admin/users",
  dashboard: "/dashboard",
  projects: "/projects",
  projectCreate: "/projects/create",
  projectDetail: (projectId: number | string) => `/projects/${projectId}`,
  chapterDetail: (projectId: number | string, chapterId: number | string) =>
    `/projects/${projectId}/chapter/${chapterId}`,
  logout: "/logout",
} as const;

function trimTrailingSlash(value: string) {
  return value.replace(/\/+$/, "");
}

function getConfiguredSsrOrigin() {
  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();
  if (apiBaseUrl && /^https?:\/\//i.test(apiBaseUrl)) {
    return trimTrailingSlash(new URL(apiBaseUrl).origin);
  }

  const devProxyTarget = import.meta.env.VITE_DEV_PROXY_TARGET?.trim();
  if (devProxyTarget && /^https?:\/\//i.test(devProxyTarget)) {
    return trimTrailingSlash(devProxyTarget);
  }

  if (import.meta.env.DEV) {
    return "http://localhost:8000";
  }

  if (typeof window !== "undefined") {
    return trimTrailingSlash(window.location.origin);
  }

  return "";
}

export function getSsrUrl(path: string) {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const origin = getConfiguredSsrOrigin();
  if (!origin) {
    return normalizedPath;
  }

  return new URL(normalizedPath, `${origin}/`).toString();
}
