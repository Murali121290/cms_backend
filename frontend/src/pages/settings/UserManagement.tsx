import { useState, useEffect, useMemo } from 'react'
import { ArrowLeft, Plus, Search, Filter, Edit2, RefreshCw, Eye, EyeOff } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { usersApi, type User, type CreateUserPayload, type UpdateUserPayload } from '@/api/users'
import { rolesApi, type RolesMaster as Role } from '@/api/workflow'
import { clientsApi } from '@/api/clients'
import { toast } from '@/store/useToastStore'
import { Badge, statusToBadge } from '@/components/ui/Badge'
import { Toggle } from '@/components/ui/Toggle'
import { Dropdown } from '@/components/ui/Dropdown'
import { Modal, ConfirmDialog } from '@/components/ui/Modal'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { MultiSelect } from '@/components/ui/MultiSelect'
import { Button } from '@/components/ui/Button'
import { Spinner, FullPageSpinner } from '@/components/ui/Spinner'
import { Card } from '@/components/ui/Card'

// ── Constants ────────────────────────────────────────────────────────────────
const PAGE_SIZE = 8

// ── Validation ────────────────────────────────────────────────────────────────
const SYSTEM_ROLES = [
  { value: '', label: 'None (Empty)' },
  { value: 'Admin', label: 'Admin' },
  { value: 'ProjectManager', label: 'ProjectManager' },
  { value: 'Viewer', label: 'Viewer' }
]

function validateCreate(f: Partial<CreateUserPayload>, users: User[]) {
  const e: Record<string, string> = {}
  if (!f.user_name?.trim())    e.user_name = 'User name is required'
  if (!f.email?.trim())        e.email     = 'Email is required'
  else if (!/\S+@\S+\.\S+/.test(f.email)) e.email = 'Invalid email address'
  else if (users.some(u => u.email === f.email)) e.email = 'Email already exists'
  if (!f.password?.trim())     e.password  = 'Password is required'
  if (!f.role)                 e.role      = 'Role is required'
  return e
}

function validateEdit(f: Partial<UpdateUserPayload>) {
  const e: Record<string, string> = {}
  if (!f.role)                 e.role      = 'Role is required'
  return e
}

// ── Create User Modal ─────────────────────────────────────────────────────────
interface CreateModalProps {
  isOpen: boolean
  onClose: () => void
  onCreated: (u: User) => void
  roles: Role[]
  users: User[]
  teams: string[]
  customerOptions: { value: string; label: string }[]
}

function CreateUserModal({ isOpen, onClose, onCreated, roles, users, teams, customerOptions }: CreateModalProps) {
  const [form, setForm] = useState<Partial<CreateUserPayload>>({ customer_access: [], additional_roles: [], active_status: true, access_level: 'standard' })
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(false)
  const [showPassword, setShowPassword] = useState(false)

  function set<K extends keyof CreateUserPayload>(key: K, value: CreateUserPayload[K]) {
    setForm(f => ({ ...f, [key]: value }))
    setErrors(e => { const n = { ...e }; delete n[key]; return n })
  }

  // Role options from roles master & defaults
  const roleOptions = useMemo(() => {
    const list = [...new Set([...roles.map(r => r.role_name), 'Admin', 'Manager', 'ProjectManager', 'Viewer'])].sort()
    return list.map(n => ({ value: n, label: n }))
  }, [roles])

  const additionalRoleOptions = useMemo(() => {
    return roleOptions.filter(opt => opt.value !== form.role)
  }, [roleOptions, form.role])

  function handleRoleChange(roleName: string) {
    set('role', roleName)
    const matched = roles.filter(r => r.role_name === roleName)
    if (matched.length >= 1) set('team', matched[0].team)
    // Remove selected primary role from additional_roles if present
    if (form.additional_roles?.includes(roleName)) {
      set('additional_roles', form.additional_roles.filter(r => r !== roleName))
    }
    const val = roleName.toLowerCase().replace(/[\s-]/g, '')
    let lvl = 'Employee'
    if (val.includes('admin')) lvl = 'Admin'
    else if (val.includes('manager') || val.includes('gm')) lvl = 'Manager'
    else if (val.includes('teamlead') || val.includes('lead')) lvl = 'TeamLead'
    else if (val.includes('customer')) lvl = 'Customer'
    set('access_level', lvl)
  }

  // Calculate combined teams preview
  const displayTeams = useMemo(() => {
    const teamSet = new Set<string>()
    if (form.team) teamSet.add(form.team)
    if (form.additional_roles) {
      form.additional_roles.forEach(ar => {
        const found = roles.find(r => r.role_name === ar)
        if (found?.team) teamSet.add(found.team)
      })
    }
    return Array.from(teamSet).join(', ') || 'Auto-filled from role'
  }, [form.team, form.additional_roles, roles])

  async function handleSubmit() {
    const generatedUsername = [form.first_name, form.last_name]
      .map(s => (s || '').trim())
      .filter(Boolean)
      .join('_')
      .toLowerCase()
      .replace(/\s+/g, '_')
    const payload = { ...form, user_name: generatedUsername }
    const errs = validateCreate(payload, users)
    if (Object.keys(errs).length) { setErrors(errs); return }
    setLoading(true)
    try {
      const user = await usersApi.create(payload as CreateUserPayload)
      const displayName = [user.first_name, user.last_name].filter(Boolean).join(' ') || user.user_name
      toast.success(`User "${displayName}" created successfully`)
      onCreated(user)
      onClose()
      setForm({ customer_access: [], additional_roles: [], active_status: true, access_level: 'standard' })
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      toast.error(msg ?? 'Failed to create user')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Create New User" size="lg" footer={
      <div className="flex justify-end gap-3">
        <Button variant="secondary" onClick={onClose} disabled={loading}>Cancel</Button>
        <Button onClick={handleSubmit} disabled={loading}>
          {loading ? <><Spinner size="sm" />Creating...</> : 'Save User'}
        </Button>
      </div>
    }>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Input label="First Name" required value={form.first_name ?? ''} onChange={e => set('first_name', e.target.value)} error={errors.first_name || errors.user_name} placeholder="e.g. John" />
        <Input label="Last Name" value={form.last_name ?? ''} onChange={e => set('last_name', e.target.value)} placeholder="e.g. Doe" />
        <Input label="Email" type="email" required value={form.email ?? ''} onChange={e => set('email', e.target.value)} error={errors.email} placeholder="john@example.com" />
        <div className="relative">
          <Input label="Password" type={showPassword ? 'text' : 'password'} required value={form.password ?? ''} onChange={e => set('password', e.target.value)} error={errors.password} placeholder="Min 8 characters" />
          <button
            type="button"
            onClick={() => setShowPassword(p => !p)}
            className="absolute right-3 top-[30px] text-muted hover:text-text cursor-pointer"
            title={showPassword ? 'Hide password' : 'Show password'}
          >
            {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
          </button>
        </div>
        <Select label="Role (Primary)" required value={form.role ?? ''} onChange={e => handleRoleChange(e.target.value)} error={errors.role}
          options={roleOptions} placeholder="Select primary role" />
        <div className="sm:col-span-2">
          <MultiSelect label="Additional Roles (Multiple Allowed)" options={additionalRoleOptions} value={form.additional_roles ?? []}
            onChange={v => set('additional_roles', v)} placeholder="Select additional roles (e.g. Accessibility Team, Non-XML, etc.)..." />
        </div>
        <Input label="Team(s)" value={displayTeams} disabled className="opacity-70 cursor-not-allowed sm:col-span-2"
          placeholder="Auto-filled from roles" hint="Set automatically from primary & additional roles" />
        <Input label="Access Level" value={form.access_level ?? 'standard'} disabled className="opacity-70 cursor-not-allowed font-mono text-xs"
          placeholder="standard" hint="Access level for system permissions" />
        <div className="sm:col-span-2">
          <MultiSelect label="Customer Access" options={customerOptions} value={form.customer_access ?? []}
            onChange={v => set('customer_access', v)} placeholder="Select customers..." />
        </div>
        <div className="sm:col-span-2">
          <MultiSelect
            label="Languages (Optional)"
            options={[
              { value: 'English', label: 'English' },
              { value: 'German', label: 'German' },
              { value: 'French', label: 'French' },
              { value: 'Spanish', label: 'Spanish' },
              { value: 'Italian', label: 'Italian' },
              { value: 'Dutch', label: 'Dutch' },
              { value: 'Portuguese', label: 'Portuguese' },
              { value: 'Swedish', label: 'Swedish' },
              { value: 'Danish', label: 'Danish' },
              { value: 'Finnish', label: 'Finnish' },
              { value: 'Norwegian', label: 'Norwegian' },
              { value: 'Polish', label: 'Polish' },
            ]}
            value={form.languages ?? []}
            onChange={v => set('languages', v)}
            placeholder="Select languages..."
          />
        </div>
      </div>
    </Modal>
  )
}

// ── Edit User Modal ───────────────────────────────────────────────────────────
interface EditModalProps {
  isOpen: boolean
  onClose: () => void
  onUpdated: (u: User) => void
  user: User | null
  roles: Role[]
  teams: string[]
  customerOptions: { value: string; label: string }[]
}

function EditUserModal({ isOpen, onClose, onUpdated, user, roles, teams, customerOptions }: EditModalProps) {
  const [form, setForm] = useState<Partial<UpdateUserPayload>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(false)
  const [showPassword, setShowPassword] = useState(false)

  useEffect(() => {
    if (user) {
      setForm({
        role: user.role || user.designation,
        designation: user.designation,
        team: user.team,
        additional_roles: user.additional_roles || [],
        customer_access: user.customer_access,
        languages: user.languages ?? [],
        active_status: user.active_status,
        access_level: user.access_level ?? 'standard',
        password: ''
      })
    }
  }, [user])

  function set<K extends keyof UpdateUserPayload>(key: K, value: UpdateUserPayload[K]) {
    setForm(f => ({ ...f, [key]: value }))
    setErrors(e => { const n = { ...e }; delete n[key]; return n })
  }

  // Role options from roles master & defaults
  const roleOptions = useMemo(() => {
    const list = [...new Set([...roles.map(r => r.role_name), 'Admin', 'Manager', 'ProjectManager', 'Viewer'])].sort()
    return list.map(n => ({ value: n, label: n }))
  }, [roles])

  const additionalRoleOptions = useMemo(() => {
    return roleOptions.filter(opt => opt.value !== form.role)
  }, [roleOptions, form.role])

  function handleRoleChange(roleName: string) {
    set('role', roleName)
    const matched = roles.filter(r => r.role_name === roleName)
    if (matched.length >= 1) set('team', matched[0].team)
    if (form.additional_roles?.includes(roleName)) {
      set('additional_roles', form.additional_roles.filter(r => r !== roleName))
    }
    const val = roleName.toLowerCase().replace(/[\s-]/g, '')
    let lvl = 'Employee'
    if (val.includes('admin')) lvl = 'Admin'
    else if (val.includes('manager') || val.includes('gm')) lvl = 'Manager'
    else if (val.includes('teamlead') || val.includes('lead')) lvl = 'TeamLead'
    else if (val.includes('customer')) lvl = 'Customer'
    set('access_level', lvl)
  }

  // Calculate combined teams preview
  const displayTeams = useMemo(() => {
    const teamSet = new Set<string>()
    if (form.team) teamSet.add(form.team)
    if (form.additional_roles) {
      form.additional_roles.forEach(ar => {
        const found = roles.find(r => r.role_name === ar)
        if (found?.team) teamSet.add(found.team)
      })
    }
    return Array.from(teamSet).join(', ') || 'Auto-filled from roles'
  }, [form.team, form.additional_roles, roles])

  async function handleSubmit() {
    const errs = validateEdit(form)
    if (Object.keys(errs).length) { setErrors(errs); return }
    if (!user) return
    setLoading(true)
    try {
      const payload: UpdateUserPayload = { ...form }
      if (!payload.password) delete payload.password
      const updated = await usersApi.update(user.id, payload)
      const displayName = [updated.first_name, updated.last_name].filter(Boolean).join(' ') || updated.user_name
      toast.success(`User "${displayName}" updated successfully`)
      onUpdated(updated)
      onClose()
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      toast.error(msg ?? 'Failed to update user')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={`Edit User — ${user?.user_name ?? ''}`} size="lg" footer={
      <div className="flex justify-end gap-3">
        <Button variant="secondary" onClick={onClose} disabled={loading}>Cancel</Button>
        <Button onClick={handleSubmit} disabled={loading}>
          {loading ? <><Spinner size="sm" />Saving...</> : 'Save Changes'}
        </Button>
      </div>
    }>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Input label="User Name" value={user?.user_name ?? ''} disabled className="opacity-60" />
        <Input label="Email" value={user?.email ?? ''} disabled className="opacity-60" />
        <Input label="First Name" value={form.first_name ?? user?.first_name ?? ''} onChange={e => set('first_name', e.target.value)} placeholder="e.g. John" />
        <Input label="Last Name" value={form.last_name ?? user?.last_name ?? ''} onChange={e => set('last_name', e.target.value)} placeholder="e.g. Doe" />
        <div className="relative">
          <Input label="New Password" type={showPassword ? 'text' : 'password'} value={form.password ?? ''} onChange={e => set('password', e.target.value)}
            placeholder="Leave blank to keep current" hint="Leave blank to keep existing password" />
          <button
            type="button"
            onClick={() => setShowPassword(p => !p)}
            className="absolute right-3 top-[30px] text-muted hover:text-text cursor-pointer"
            title={showPassword ? 'Hide password' : 'Show password'}
          >
            {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
          </button>
        </div>
        <Select label="Role (Primary)" required value={form.role ?? ''} onChange={e => handleRoleChange(e.target.value)} error={errors.role}
          options={roleOptions} placeholder="Select primary role" />
        <div className="sm:col-span-2">
          <MultiSelect label="Additional Roles (Multiple Allowed)" options={additionalRoleOptions} value={form.additional_roles ?? []}
            onChange={v => set('additional_roles', v)} placeholder="Select additional roles (e.g. Accessibility Team, Non-XML, etc.)..." />
        </div>
        <Input label="Team(s)" value={displayTeams} disabled className="opacity-70 cursor-not-allowed sm:col-span-2"
          placeholder="Auto-filled from roles" hint="Set automatically from primary & additional roles" />
        <Input label="Access Level" value={form.access_level ?? 'standard'} disabled className="opacity-70 cursor-not-allowed font-mono text-xs"
          placeholder="standard" hint="Access level for system permissions" />
        <div className="sm:col-span-2">
          <MultiSelect label="Customer Access" options={customerOptions} value={form.customer_access ?? []}
            onChange={v => set('customer_access', v)} placeholder="Select customers..." />
        </div>
        <div className="sm:col-span-2">
          <MultiSelect
            label="Languages (Optional)"
            options={[
              { value: 'English', label: 'English' },
              { value: 'German', label: 'German' },
              { value: 'French', label: 'French' },
              { value: 'Spanish', label: 'Spanish' },
              { value: 'Italian', label: 'Italian' },
              { value: 'Dutch', label: 'Dutch' },
              { value: 'Portuguese', label: 'Portuguese' },
              { value: 'Swedish', label: 'Swedish' },
              { value: 'Danish', label: 'Danish' },
              { value: 'Finnish', label: 'Finnish' },
              { value: 'Norwegian', label: 'Norwegian' },
              { value: 'Polish', label: 'Polish' },
            ]}
            value={form.languages ?? []}
            onChange={v => set('languages', v)}
            placeholder="Select languages..."
          />
        </div>
      </div>
    </Modal>
  )
}

// ── Main Page ─────────────────────────────────────────────────────────────────
export function UserManagement() {
  const navigate = useNavigate()
  const [users, setUsers]       = useState<User[]>([])
  const [roles, setRoles]       = useState<Role[]>([])
  const [clients, setClients]   = useState<{ division: string; company: string | null }[]>([])
  const [loading, setLoading]   = useState(true)
  const [search, setSearch]     = useState('')
  const [filterRole, setFilterRole]   = useState('')
  const [filterTeam, setFilterTeam]   = useState('')
  const [filterStatus, setFilterStatus] = useState('')
  const [filterCustomer, setFilterCustomer] = useState('')
  const [page, setPage]         = useState(1)
  const [createOpen, setCreateOpen] = useState(false)
  const [editUser, setEditUser]     = useState<User | null>(null)
  const [confirmUser, setConfirmUser] = useState<User | null>(null)
  const [statusLoading, setStatusLoading] = useState<number | null>(null)

  useEffect(() => {
    Promise.all([usersApi.list(), rolesApi.listActive(), clientsApi.list()])
      .then(([u, r, c]) => {
        setUsers(u); setRoles(r)
        setClients(c.map(x => ({ division: x.division ?? '', company: x.company })))
      })
      .catch(() => toast.error('Failed to load data'))
      .finally(() => setLoading(false))
  }, [])

  const filtered = useMemo(() => {
    const q = search.toLowerCase()
    return users.filter(u =>
      (!q || u.user_name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q)) &&
      (!filterRole   || u.role === filterRole) &&
      (!filterTeam   || u.team === filterTeam) &&
      (!filterStatus || (filterStatus === 'active' ? u.active_status : !u.active_status)) &&
      (!filterCustomer || (u.customer_access || []).includes(filterCustomer))
    )
  }, [users, search, filterRole, filterTeam, filterStatus, filterCustomer])

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const pageData   = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)

  useEffect(() => { setPage(1) }, [search, filterRole, filterTeam, filterStatus, filterCustomer])

  async function handleToggleStatus(user: User) {
    if (!user.active_status) {
      // Reactivate immediately
      await doStatusChange(user, true)
    } else {
      setConfirmUser(user)
    }
  }

  async function doStatusChange(user: User, status: boolean) {
    setStatusLoading(user.id)
    try {
      const updated = await usersApi.setStatus(user.id, status)
      setUsers(us => us.map(u => u.id === updated.id ? updated : u))
      toast.success(`${updated.user_name} is now ${status ? 'active' : 'inactive'}`)
    } catch {
      toast.error('Failed to update status')
    } finally {
      setStatusLoading(null)
    }
  }

  const teamOptions = [...new Set(users.map(u => u.team))].sort()
  const customerOptions = clients.map(c => ({
    value: c.division,
    label: c.company ? `${c.division} — ${c.company}` : c.division,
  }))

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex items-center gap-3">
        <button onClick={() => navigate('/settings')} className="p-2 rounded-lg hover:bg-card border border-transparent hover:border-border text-muted hover:text-text transition-all">
          <ArrowLeft size={16} />
        </button>
        <div className="flex-1">
          <h2 className="text-xl font-bold text-text">User Management</h2>
          <p className="text-xs text-muted mt-0.5">{users.length} total users</p>
        </div>
        <Button onClick={() => setCreateOpen(true)} leftIcon={<Plus size={15} />}>
          Create New User
        </Button>
      </div>

      {/* Filters */}
      <Card className="p-4">
        <div className="flex flex-nowrap gap-3 items-center justify-between">
          <div className="w-[280px] shrink-0">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
              <input
                value={search} onChange={e => setSearch(e.target.value)}
                placeholder="Search by name or email..."
                type="search"
                name="user-management-search"
                autoComplete="off"
                className="w-full pl-9 pr-4 py-2 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all text-text placeholder:text-muted"
              />
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Filter size={14} className="text-muted" />
            <span className="text-xs text-muted font-medium">Filters:</span>
          </div>

          <Dropdown
            variant="inline"
            searchable
            value={filterRole}
            onChange={setFilterRole}
            className="w-[150px] h-9 px-3 text-sm"
            options={[
              { value: '', label: 'All Roles' },
              ...roles.map(r => ({ value: r.role_name, label: r.role_name })),
            ]}
          />

          <Dropdown
            variant="inline"
            searchable
            value={filterTeam}
            onChange={setFilterTeam}
            className="w-[150px] h-9 px-3 text-sm"
            options={[
              { value: '', label: 'All Teams' },
              ...teamOptions.map(t => ({ value: t, label: t })),
            ]}
          />

          <Dropdown
            variant="inline"
            value={filterStatus}
            onChange={setFilterStatus}
            className="w-[130px] h-9 px-3 text-sm"
            options={[
              { value: '', label: 'All Status' },
              { value: 'active', label: 'Active' },
              { value: 'inactive', label: 'Inactive' },
            ]}
          />

          <Dropdown
            variant="inline"
            searchable
            value={filterCustomer}
            onChange={setFilterCustomer}
            className="w-[160px] h-9 px-3 text-sm"
            options={[
              { value: '', label: 'All Customers' },
              ...customerOptions,
            ]}
          />

          <button
            onClick={() => { setSearch(''); setFilterRole(''); setFilterTeam(''); setFilterStatus(''); setFilterCustomer('') }}
            className={`flex items-center gap-1 text-xs text-danger hover:underline transition-opacity ${
              search || filterRole || filterTeam || filterStatus || filterCustomer ? 'visible opacity-100' : 'invisible opacity-0 pointer-events-none'
              }`}
          >
            <RefreshCw size={12} /> Clear
          </button>
        </div>
      </Card>

      {/* Table */}
      <Card>
        {loading ? <FullPageSpinner /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-background">
                  {['User', 'First Name', 'Last Name', 'Email', 'Role', 'Designation', 'Access Level', 'Team', 'Customer Access', 'Status', 'Actions'].map(h => (
                    <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wide whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {pageData.length === 0 ? (
                  <>
                    <tr><td colSpan={11} className="px-4 py-12 text-center text-muted text-sm">No users found</td></tr>
                    {Array.from({ length: PAGE_SIZE - 1 }).map((_, i) => (
                      <tr key={`pad-${i}`}><td colSpan={11} className="py-[22px]" /></tr>
                    ))}
                  </>
                ) : (
                  <>
                    {pageData.map(user => (
                      <tr key={user.id} className="hover:bg-background/60 transition-colors">
                        {/* User */}
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-3">
                            <div className="w-8 h-8 rounded-full flex items-center justify-center text-[11px] font-bold flex-shrink-0" style={{ backgroundColor: 'color-mix(in srgb, var(--color-primary) 12%, white)', color: 'var(--color-primary)' }}>
                              {user.user_name[0].toUpperCase()}
                            </div>
                            <span className="font-medium text-text">{user.user_name}</span>
                          </div>
                        </td>
                        {/* First Name */}
                        <td className="px-4 py-3 text-text">{user.first_name || '—'}</td>
                        {/* Last Name */}
                        <td className="px-4 py-3 text-text">{user.last_name || '—'}</td>
                        {/* Email */}
                        <td className="px-4 py-3 text-muted">{user.email}</td>
                        {/* Role */}
                        <td className="px-4 py-3">
                          <div className="flex flex-col gap-1">
                            {user.role ? (
                              <Badge variant={statusToBadge('in-progress')} className="bg-purple-100 text-purple-700 border-purple-200">
                                {user.role}
                              </Badge>
                            ) : (
                              <span className="text-xs text-muted-foreground">—</span>
                            )}
                            {user.additional_roles && user.additional_roles.length > 0 && (
                              <div className="flex flex-wrap gap-1 mt-0.5">
                                {user.additional_roles.map(ar => (
                                  <span key={ar} className="text-[10px] px-1.5 py-0.5 bg-purple-50 text-purple-600 rounded border border-purple-200 font-medium">
                                    +{ar}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        </td>
                        {/* Designation */}
                        <td className="px-4 py-3 text-text font-medium">{user.designation || '—'}</td>
                        {/* Access Level */}
                        <td className="px-4 py-3 font-medium">
                          <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold ${
                            (user.access_level || 'Employee') === 'Admin' ? 'bg-red-100 text-red-700 border border-red-200' :
                            (user.access_level || 'Employee') === 'Manager' ? 'bg-blue-100 text-blue-700 border border-blue-200' :
                            (user.access_level || 'Employee') === 'TeamLead' ? 'bg-amber-100 text-amber-700 border border-amber-200' :
                            (user.access_level || 'Employee') === 'Customer' ? 'bg-purple-100 text-purple-700 border border-purple-200' :
                            'bg-gray-100 text-gray-700 border border-gray-200'
                          }`}>
                            {user.access_level || 'Employee'}
                          </span>
                        </td>
                        {/* Team */}
                        <td className="px-4 py-3 text-text">
                          <div>
                            <span>{user.team || '—'}</span>
                            {user.additional_teams && user.additional_teams.length > 0 && (
                              <div className="text-[11px] text-muted mt-0.5">
                                {user.additional_teams.filter(t => t !== user.team).join(', ')}
                              </div>
                            )}
                          </div>
                        </td>
                        {/* Customer Access */}
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1 max-w-[180px]">
                            {user.customer_access.slice(0, 3).map(c => (
                              <span key={c} className="text-[10px] px-1.5 py-0.5 bg-accent text-primary rounded font-medium">{c}</span>
                            ))}
                            {user.customer_access.length > 3 && (
                              <span className="text-[10px] px-1.5 py-0.5 bg-border text-muted rounded font-medium">+{user.customer_access.length - 3}</span>
                            )}
                          </div>
                        </td>
                        {/* Status toggle */}
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2">
                            {statusLoading === user.id ? (
                              <Spinner size="sm" />
                            ) : (
                              <Toggle checked={user.active_status} onChange={() => handleToggleStatus(user)} />
                            )}
                            <span className={`text-xs font-medium ${user.active_status ? 'text-success' : 'text-muted'}`}>
                              {user.active_status ? 'Active' : 'Inactive'}
                            </span>
                          </div>
                        </td>
                        {/* Actions */}
                        <td className="px-4 py-3">
                          <button
                            onClick={() => setEditUser(user)}
                            className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-primary bg-accent rounded-lg hover:bg-primary hover:text-white transition-colors"
                          >
                            <Edit2 size={12} /> Edit
                          </button>
                        </td>
                      </tr>
                    ))}
                    {Array.from({ length: PAGE_SIZE - pageData.length }).map((_, i) => (
                      <tr key={`pad-${i}`}><td colSpan={8} className="py-[22px]" /></tr>
                    ))}
                  </>
                )}
              </tbody>
            </table>

            {/* Pagination — always rendered to prevent layout shift */}
            <div className="flex items-center justify-between px-4 py-3 border-t border-border">
              <p className="text-xs text-muted">
                Showing {filtered.length === 0 ? 0 : (page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, filtered.length)} of {filtered.length} users
              </p>
              <div className={`flex items-center gap-1 ${totalPages <= 1 ? 'invisible' : ''}`}>
                <button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page === 1}
                  className="px-3 py-1.5 text-xs border border-border rounded-lg hover:bg-background disabled:opacity-40 disabled:cursor-not-allowed text-text transition-colors">
                  Previous
                </button>
                {Array.from({ length: totalPages }, (_, i) => i + 1).map(p => (
                  <button key={p} onClick={() => setPage(p)}
                    className={`px-3 py-1.5 text-xs rounded-lg border transition-colors ${p === page ? 'bg-primary text-white border-primary' : 'border-border hover:bg-background text-text'}`}>
                    {p}
                  </button>
                ))}
                <button onClick={() => setPage(p => Math.min(totalPages, p + 1))} disabled={page === totalPages}
                  className="px-3 py-1.5 text-xs border border-border rounded-lg hover:bg-background disabled:opacity-40 disabled:cursor-not-allowed text-text transition-colors">
                  Next
                </button>
              </div>
            </div>
          </div>
        )}
      </Card>

      {/* Modals */}
      <CreateUserModal
        isOpen={createOpen} onClose={() => setCreateOpen(false)}
        onCreated={u => setUsers(us => [u, ...us])}
        roles={roles} users={users}
        teams={teamOptions} customerOptions={customerOptions}
      />
      <EditUserModal
        isOpen={!!editUser} onClose={() => setEditUser(null)}
        onUpdated={u => setUsers(us => us.map(x => x.id === u.id ? u : x))}
        user={editUser} roles={roles}
        teams={teamOptions} customerOptions={customerOptions}
      />
      <ConfirmDialog
        isOpen={!!confirmUser}
        onClose={() => setConfirmUser(null)}
        onConfirm={async () => {
          if (confirmUser) {
            await doStatusChange(confirmUser, false)
            setConfirmUser(null)
          }
        }}
        title="Deactivate User"
        message={`Are you sure you want to deactivate "${confirmUser?.user_name}"? They will lose access to the system immediately.`}
        confirmLabel="Deactivate"
      />
    </div>
  )
}
