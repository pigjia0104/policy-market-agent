import type { TableEvent } from "../../store";

interface Props {
  tables: TableEvent[];
}

export default function TableBlock({ tables }: Props) {
  if (!tables || tables.length === 0) return null;

  return (
    <div className="mb-2 space-y-2">
      {tables.map((t, i) => (
        <div key={i} className="overflow-x-auto">
          <table className="min-w-full text-sm border border-gray-200 rounded">
            <thead>
              <tr className="bg-gray-100">
                {t.columns.map((col, j) => (
                  <th key={j} className="px-3 py-1.5 text-left font-medium text-gray-700 border-b">
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {t.rows.map((row, ri) => (
                <tr key={ri} className={ri % 2 === 0 ? "bg-white" : "bg-gray-50"}>
                  {row.map((cell, ci) => (
                    <td key={ci} className="px-3 py-1 text-gray-600 border-b border-gray-100">
                      {String(cell ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
