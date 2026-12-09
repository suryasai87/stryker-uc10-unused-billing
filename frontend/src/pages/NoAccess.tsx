import { ShieldOff } from "lucide-react";
import { Card } from "@/components/ui";
import { useMe } from "@/lib/me";

export function NoAccess() {
  const { me } = useMe();
  return (
    <Card className="mx-auto mt-10 max-w-xl text-center">
      <ShieldOff className="mx-auto mb-2 text-warning" />
      <h2 className="text-ui-lg font-semibold">No role assigned yet</h2>
      <p className="mt-1 text-ui-base text-muted-foreground">
        You are signed in as {me?.email}. Unused billing data is restricted to Customer Service, Finance, Sales and
        Country Managers. Ask an app admin to grant you a role on the Admin page.
      </p>
    </Card>
  );
}
