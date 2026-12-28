// frontend/src/components/Reports/ParallelRunPanel.jsx
// Parallel run (Phase 6, docs/parallel-run.md): upload the legacy system's
// trial balance and reconcile it with this system's, account by account.
import { CheckCircle, FileSpreadsheet, GitCompare, XCircle } from 'lucide-react';
import { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import { useParallelRunCompare } from '../../hooks/useApi/reportsAndDashboard';

const LABELS = {
  en: {
    title: 'Parallel run: compare with the legacy system',
    intro: 'Upload the legacy trial balance (CSV or Excel: account code, and debit/credit or balance). Posted entries up to the date are compared account by account.',
    legacy: 'Legacy trial balance',
    mapping: 'Account mapping (optional: legacy_code, system_code)',
    asOf: 'As of date',
    tolerance: 'Tolerance',
    compare: 'Compare',
    excel: 'Download Excel with sign-off',
    reconciled: 'Reconciled: every account matches',
    differences: 'Differences to explain',
    matched: 'Matched', different: 'Different', missing_in_system: 'Missing in system', missing_in_legacy: 'Missing in legacy',
    legacyNet: 'Legacy net', systemNet: 'System net',
    code: 'Account', name: 'Name', legacyBalance: 'Legacy', systemBalance: 'System', difference: 'Difference', status: 'Status',
    onlyDifferences: 'Accounts that do not match',
    chooseFile: 'Choose the legacy trial balance file',
  },
  ar: {
    title: 'التشغيل الموازي: المقارنة مع النظام الحالي',
    intro: 'ارفع ميزان المراجعة من النظام الحالي (CSV أو Excel: رمز الحساب، ومدين/دائن أو الرصيد). تُقارن القيود المرحّلة حتى التاريخ حسابًا بحساب.',
    legacy: 'ميزان المراجعة من النظام الحالي',
    mapping: 'ملف ربط الحسابات (اختياري: legacy_code, system_code)',
    asOf: 'حتى تاريخ',
    tolerance: 'السماحية',
    compare: 'قارن',
    excel: 'تنزيل ملف Excel مع التوقيعات',
    reconciled: 'مطابق: كل الحسابات متطابقة',
    differences: 'فروق تحتاج إلى شرح',
    matched: 'مطابق', different: 'مختلف', missing_in_system: 'غير موجود في النظام', missing_in_legacy: 'غير موجود في النظام الحالي',
    legacyNet: 'صافي النظام الحالي', systemNet: 'صافي النظام الجديد',
    code: 'الحساب', name: 'الاسم', legacyBalance: 'النظام الحالي', systemBalance: 'النظام الجديد', difference: 'الفرق', status: 'الحالة',
    onlyDifferences: 'الحسابات غير المطابقة',
    chooseFile: 'اختر ملف ميزان المراجعة',
  },
};

// A failed Excel request comes back as a Blob: read the JSON message out of it.
const errorMessage = async (error) => {
  const data = error?.response?.data;
  if (data instanceof Blob) {
    try {
      return JSON.parse(await data.text()).message;
    } catch {
      return error.message;
    }
  }
  return data?.message || error?.message;
};

const ParallelRunPanel = () => {
  const { language } = useLanguage();
  const text = LABELS[language] || LABELS.en;
  const compare = useParallelRunCompare();
  const [legacyFile, setLegacyFile] = useState(null);
  const [mappingFile, setMappingFile] = useState(null);
  const [asOfDate, setAsOfDate] = useState(new Date().toISOString().split('T')[0]);
  const [tolerance, setTolerance] = useState('0.01');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');

  const run = async (excel) => {
    setError('');
    if (!legacyFile) {
      setError(text.chooseFile);
      return;
    }
    try {
      const data = await compare.mutateAsync({ legacyFile, mappingFile, asOfDate, tolerance, excel });
      if (data) setResult(data);
    } catch (err) {
      setError(await errorMessage(err));
    }
  };

  const summary = result?.summary;
  const unmatched = (result?.rows || []).filter((row) => row.status !== 'matched');

  return (
    <div className="card">
      <div className="card-header">
        <h3 className="text-lg font-medium text-gray-900 dark:text-white flex items-center">
          <GitCompare className="h-5 w-5 mr-2" />
          {text.title}
        </h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">{text.intro}</p>
      </div>
      <div className="card-body space-y-4">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
          <label className="block text-sm md:col-span-2">
            <span className="block mb-1 font-medium text-gray-700 dark:text-gray-300">{text.legacy}</span>
            <input type="file" accept=".csv,.xlsx" className="form-input"
                   onChange={(e) => setLegacyFile(e.target.files[0] || null)} />
          </label>
          <label className="block text-sm">
            <span className="block mb-1 font-medium text-gray-700 dark:text-gray-300">{text.asOf}</span>
            <input type="date" className="form-input" value={asOfDate}
                   onChange={(e) => setAsOfDate(e.target.value)} />
          </label>
          <label className="block text-sm">
            <span className="block mb-1 font-medium text-gray-700 dark:text-gray-300">{text.tolerance}</span>
            <input type="number" step="0.01" min="0" className="form-input" value={tolerance}
                   onChange={(e) => setTolerance(e.target.value)} />
          </label>
          <label className="block text-sm md:col-span-2">
            <span className="block mb-1 font-medium text-gray-700 dark:text-gray-300">{text.mapping}</span>
            <input type="file" accept=".csv,.xlsx" className="form-input"
                   onChange={(e) => setMappingFile(e.target.files[0] || null)} />
          </label>
          <div className="flex items-end space-x-2 md:col-span-2">
            <button type="button" className="btn-primary" disabled={compare.isLoading} onClick={() => run(false)}>
              <GitCompare className="h-4 w-4 mr-2" />
              {text.compare}
            </button>
            <button type="button" className="btn-secondary" disabled={compare.isLoading} onClick={() => run(true)}>
              <FileSpreadsheet className="h-4 w-4 mr-2" />
              {text.excel}
            </button>
          </div>
        </div>

        {error && <p className="text-sm text-red-600" role="alert">{error}</p>}

        {summary && (
          <div className="space-y-3">
            <div className={`flex items-center text-sm font-medium ${summary.ok ? 'text-green-700' : 'text-amber-700'}`}>
              {summary.ok ? <CheckCircle className="h-5 w-5 mr-2" /> : <XCircle className="h-5 w-5 mr-2" />}
              {summary.ok ? text.reconciled : text.differences}
              <span className="ml-2 text-gray-500">({summary.as_of_date})</span>
            </div>
            <div className="grid grid-cols-2 gap-2 text-sm md:grid-cols-6">
              {['matched', 'different', 'missing_in_system', 'missing_in_legacy'].map((key) => (
                <div key={key} className="rounded-sm border p-2">
                  <div className="text-gray-500">{text[key]}</div>
                  <div className="text-lg font-semibold">{summary[key]}</div>
                </div>
              ))}
              <div className="rounded-sm border p-2">
                <div className="text-gray-500">{text.legacyNet}</div>
                <div className="text-lg font-semibold">{summary.legacy_net}</div>
              </div>
              <div className="rounded-sm border p-2">
                <div className="text-gray-500">{text.systemNet}</div>
                <div className="text-lg font-semibold">{summary.system_net}</div>
              </div>
            </div>
            {unmatched.length > 0 && (
              <div className="max-h-80 overflow-auto">
                <h4 className="mb-2 text-sm font-medium">{text.onlyDifferences}</h4>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left">
                      <th className="py-1">{text.code}</th>
                      <th>{text.name}</th>
                      <th className="text-right">{text.legacyBalance}</th>
                      <th className="text-right">{text.systemBalance}</th>
                      <th className="text-right">{text.difference}</th>
                      <th>{text.status}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {unmatched.map((row) => (
                      <tr key={row.account_code} className="border-b">
                        <td className="py-1 font-mono">{row.account_code}</td>
                        <td>{row.account_name}</td>
                        <td className="text-right font-mono">{row.legacy_balance}</td>
                        <td className="text-right font-mono">{row.system_balance}</td>
                        <td className="text-right font-mono">{row.difference}</td>
                        <td>{text[row.status] || row.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default ParallelRunPanel;
