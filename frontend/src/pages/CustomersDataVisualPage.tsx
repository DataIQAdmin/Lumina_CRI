import { useState } from 'react'

import { api } from '../api/client'
import { useApi } from '../api/useApi'
import { BreakdownCard, type Filters } from '../components/BreakdownCard'
import { Head } from '../components/dq/kit'

// Customers data visual: a bar chart of how many customers come from each country, or split by any other fact
// the breakdown knows (KYC status, trust band, gender, age...). Administrators only: the route is not
// registered for other roles, and the API (GET /api/customers/breakdown/) refuses them as well.
export function CustomersDataVisualPage() {
  const [by, setBy] = useState('country')
  const [filters, setFilters] = useState<Filters>({})
  const query = new URLSearchParams(
    Object.entries(filters).flatMap(([k, values]) => (values ?? []).map((v) => [k, v])),
  ).toString()
  const data = useApi(() => api.customerBreakdown(by, query), [by, query])

  return (
    <>
      <Head title="Customers data visual" text="Where your customers are from, and how they split by other facts. Counts only." />
      <BreakdownCard
        description="How many customers come from each country. Pick another fact to split by, or click a bar to filter the chart."
        data={data.data}
        error={data.error}
        filters={filters}
        onBy={setBy}
        onFilters={setFilters}
      />
    </>
  )
}
