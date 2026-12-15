import Stage from "@/components/Stage";
export default async function Play({ params }: { params: Promise<{ sessionId: string }> }) {
  const { sessionId } = await params;
  return <Stage key={sessionId} id={sessionId} />;
}
