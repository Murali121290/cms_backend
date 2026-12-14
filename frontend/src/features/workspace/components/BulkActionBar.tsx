import { useWorkspaceUi } from "../WorkspaceContext";
import type { BulkAction, WorkspaceItem } from "../types";
import { bulkActionsFor } from "../utils/moves";
import { rankPeople } from "./AssigneePicker";
import { GroupActionBar } from "./GroupActionBar";

interface Props {
  selected: WorkspaceItem[];
  onAction: (action: BulkAction, assignee?: string | null) => void;
  onClear: () => void;
  onExport?: () => void;
  selectAll?: { count: number; run: () => void };
}

/** Workspace page flavour of the group action bar (people + rights from the workspace context). */
export function BulkActionBar({ selected, onAction, onClear, onExport, selectAll }: Props) {
  const ui = useWorkspaceUi();
  const actionsOf = (i: WorkspaceItem) => bulkActionsFor(i, { viewer: ui.viewer, canManage: ui.canManage(i.stage_name, i) });
  const stages = [...new Set(selected.filter((i) => actionsOf(i).includes("assign")).map((i) => i.stage_name))];
  return (
    <GroupActionBar
      selected={selected}
      actionsOf={actionsOf}
      people={rankPeople(ui.peopleFor(stages), ui.items)}
      nameOf={ui.nameOf}
      peopleFootnote={stages.length > 1 ? `People from ${stages.length} stages · sorted by workload` : undefined}
      onAction={onAction}
      onClear={onClear}
      onExport={onExport}
      selectAll={selectAll}
    />
  );
}
