import { NavLink, Navigate, Route, Routes } from 'react-router-dom'

import { DataQualityPage } from '../DataQualityPage'
import { FieldMappingPage } from '../FieldMappingPage'
import { RegexLibraryPage } from '../RegexLibraryPage'
import { SourcesPage } from '../SourcesPage'

// Studio > Data: the data pipeline, in order: sources, field mapping, profiling, rules, silver, plus the regex library.
export function DataSection() {
  return (
    <div className="studio-section">
      <nav className="studio-subnav" aria-label="Data">
        <NavLink to="/studio/data/sources" className="studio-subtab">Sources</NavLink>
        <NavLink to="/studio/data/field-mapping" className="studio-subtab">Field mapping</NavLink>
        <NavLink to="/studio/data/profiling" className="studio-subtab">Data profiling</NavLink>
        <NavLink to="/studio/data/rules" className="studio-subtab">Rules</NavLink>
        <NavLink to="/studio/data/silver" className="studio-subtab">Silver layer</NavLink>
        <NavLink to="/studio/data/regex" className="studio-subtab">Regex library</NavLink>
      </nav>
      <Routes>
        <Route index element={<Navigate to="/studio/data/sources" replace />} />
        <Route path="sources" element={<SourcesPage />} />
        <Route path="profiling" element={<DataQualityPage stage="profiling" />} />
        <Route path="rules" element={<DataQualityPage stage="rules" />} />
        <Route path="silver" element={<DataQualityPage stage="silver" />} />
        <Route path="field-mapping" element={<FieldMappingPage />} />
        <Route path="regex" element={<RegexLibraryPage />} />
        <Route path="*" element={<Navigate to="/studio/data/sources" replace />} />
      </Routes>
    </div>
  )
}
