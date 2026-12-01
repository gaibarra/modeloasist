import { ExecutiveHoursReport, ExecutiveHoursParams } from "@/components/executive-hours-report";
export default function CampusHoursPage({ searchParams }: { searchParams: Promise<ExecutiveHoursParams> }) {
  return <ExecutiveHoursReport searchParams={searchParams} />;
}
