"use client";

import { use } from "react";
import { ReviewWorkspace } from "@/components/review";

export default function SheetReviewPage({ params }: { params: Promise<{ id: string; sheetId: string }> }) {
  const { id, sheetId } = use(params);
  return <ReviewWorkspace projectId={id} sheetId={sheetId} />;
}
