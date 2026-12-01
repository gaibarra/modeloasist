import { ExecutiveHoursReport, ExecutiveHoursParams } from "@/components/executive-hours-report";
export default function DepartmentHoursPage({ searchParams }: { searchParams: Promise<ExecutiveHoursParams> }) {
  return <ExecutiveHoursReport searchParams={searchParams} departmentOnly />;
}
