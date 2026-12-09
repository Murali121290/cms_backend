type NavigateFn = (to: string) => void | Promise<void>

let registeredNavigate: NavigateFn | null = null

/** Register the root router's navigate function for components mounted outside <RouterProvider>. */
export function registerRouterNavigate(fn: NavigateFn): void {
  registeredNavigate = fn
}

/** Navigate using the registered root router without creating a direct import cycle on @/routes. */
export function navigateApp(to: string): void {
  void registeredNavigate?.(to)
}
