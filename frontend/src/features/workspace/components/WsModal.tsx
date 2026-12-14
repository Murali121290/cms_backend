import type { ComponentProps } from "react";

import { Modal } from "@/components/ui/Modal";

/** The app's Modal with the workspace's heading style (serif title). Same props and behaviour. */
export function WsModal(props: ComponentProps<typeof Modal>) {
  return <Modal titleClassName="font-serif text-xl font-bold tracking-tight" {...props} />;
}
