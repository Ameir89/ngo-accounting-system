// frontend/src/pages/Reports.jsx
import { Calendar, Download, Eye, FileSpreadsheet, FileText } from 'lucide-react';
import { createContext, useContext, useState } from 'react';
import { OrgWideScopeNotice } from '../components/Governance/shared';
import Modal from '../components/UI/Modal';
import ParallelRunPanel from '../components/Reports/ParallelRunPanel';
import { useAuth } from '../contexts/AuthContext';
import { useLanguage } from '../contexts/LanguageContext';
import {
  useExportReport,
  useGenerateReport,
  useReportBudgets,
  useReportProjects,
} from '../hooks/useApi/reportsAndDashboard';

const today = () => new Date().toISOString().split('T')[0];

// The base currency of the report being shown (report_info.currency).
const ReportCurrencyContext = createContext(undefined);

// Amount formatter for report views: signed (negatives keep their minus sign)
// and in the report's base currency.
const useReportMoney = () => {
  const { formatCurrency } = useLanguage();
  const currency = useContext(ReportCurrencyContext);
  return (amount) => formatCurrency(amount, currency);
};
const startOfYear = () => `${new Date().getFullYear()}-01-01`;

// Each report declares the inputs its backend endpoint accepts (backend/api/reports.py)
// and the exports available for it (backend/api/data_exchange.py).
const reportTypes = [
  {
    id: 'trial-balance',
    name: 'Trial Balance',
    nameAr: 'ميزان المراجعة',
    description: 'Debit and credit balances of all accounts',
    icon: FileSpreadsheet,
    color: 'bg-blue-500',
    inputs: ['as_of_date'],
    exports: [
      { kind: 'trial-balance', format: 'pdf', label: 'Export PDF' },
      { kind: 'trial-balance', format: 'excel', label: 'Export Excel' },
      { kind: 'trial-balance', format: 'csv', label: 'Export CSV' },
    ],
  },
  {
    id: 'balance-sheet',
    name: 'Balance Sheet',
    nameAr: 'الميزانية العمومية',
    description: 'Assets, liabilities, and equity as of a date',
    icon: FileText,
    color: 'bg-green-500',
    inputs: ['as_of_date'],
    exports: [],
  },
  {
    id: 'income-statement',
    name: 'Statement of Activities',
    nameAr: 'قائمة الأنشطة',
    description: 'Revenue and expenses for a period',
    icon: FileText,
    color: 'bg-purple-500',
    inputs: ['start_date', 'end_date'],
    exports: [
      { kind: 'financial-statements', format: 'excel', label: 'Export Financial Statements (Excel)' },
    ],
  },
  {
    id: 'cash-flow',
    name: 'Cash Flow Statement',
    nameAr: 'قائمة التدفق النقدي',
    description: 'Cash inflows and outflows for a period',
    icon: FileText,
    color: 'bg-orange-500',
    inputs: ['start_date', 'end_date'],
    exports: [],
  },
  {
    id: 'grant-utilization',
    name: 'Grant Utilization',
    nameAr: 'استخدام المنح',
    description: 'Spending against each active grant',
    icon: FileSpreadsheet,
    color: 'bg-indigo-500',
    inputs: [],
    exports: [],
  },
  {
    id: 'project-financial-summary',
    name: 'Project Financial Summary',
    nameAr: 'الملخص المالي للمشاريع',
    description: 'Budget, expenses and funding by project',
    icon: FileSpreadsheet,
    color: 'bg-pink-500',
    inputs: ['start_date', 'end_date', 'project_id'],
    exports: [],
  },
  {
    id: 'budget-comparison',
    name: 'Budget vs Actual',
    nameAr: 'الموازنة مقابل الفعلي',
    description: 'Budgeted and actual amounts by budget line',
    icon: FileSpreadsheet,
    color: 'bg-teal-500',
    inputs: ['budget_id', 'period'],
    exports: [],
  },
];

const Reports = () => {
  const [selectedReport, setSelectedReport] = useState('trial-balance');
  const [values, setValues] = useState({
    as_of_date: today(),
    start_date: startOfYear(),
    end_date: today(),
    project_id: '',
    budget_id: '',
    period: 'monthly',
  });
  const [showPreview, setShowPreview] = useState(false);
  const [report, setReport] = useState(null); // { type, params, data }

  const { t, formatDate } = useLanguage();
  const { hasPermission, user } = useAuth();
  // G25: organization-wide reports answer 403 to unit-scoped users.
  const [scopeDenied, setScopeDenied] = useState(false);
  const unitScoped = user?.data_scope === 'unit' || scopeDenied;

  const selectedReportConfig = reportTypes.find(r => r.id === selectedReport);
  const inputs = selectedReportConfig.inputs;

  const { data: projects = [] } = useReportProjects(
    inputs.includes('project_id') && hasPermission('project_read')
  );
  const { data: budgets = [] } = useReportBudgets(
    inputs.includes('budget_id') && hasPermission('budget_read')
  );

  const generateReport = useGenerateReport();
  const exportReport = useExportReport();

  const setValue = (field) => (e) => setValues(prev => ({ ...prev, [field]: e.target.value }));

  const handleGenerateReport = async () => {
    const params = Object.fromEntries(inputs.map(name => [name, values[name]]));
    try {
      const data = await generateReport.mutateAsync({ reportType: selectedReport, params });
      setReport({ type: selectedReport, params, data });
      setShowPreview(true);
    } catch (error) {
      // The api.js interceptor already reported the error
      // (the page itself needs reports_read, so a 403 here is the data scope)
      if (error?.response?.status === 403) setScopeDenied(true);
    }
  };

  const handleExportReport = async ({ kind, format }) => {
    if (!report) return;
    try {
      await exportReport.mutateAsync({ kind, format, params: report.params });
    } catch {
      // The api.js interceptor already reported the error
    }
  };

  const dateRangeInvalid =
    inputs.includes('start_date') && inputs.includes('end_date') &&
    values.start_date && values.end_date && values.start_date > values.end_date;

  const dateInput = (field, label) => (
    <div key={field}>
      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
        {label}
      </label>
      <div className="mt-1 relative">
        <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
          <Calendar className="h-5 w-5 text-gray-400" />
        </div>
        <input
          type="date"
          className="form-input pl-10!"
          value={values[field]}
          onChange={setValue(field)}
        />
      </div>
    </div>
  );

  const reportConfig = report && reportTypes.find(r => r.id === report.type);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div>
        <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl">
          {t('reports')}
        </h2>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          Generate and export financial reports for your organization
        </p>
      </div>

      {unitScoped && <OrgWideScopeNotice />}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Report Selection */}
        <div className="lg:col-span-1">
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                Select Report Type
              </h3>
            </div>
            <div className="card-body p-0">
              <div className="space-y-1">
                {reportTypes.map((reportType) => {
                  const Icon = reportType.icon;
                  return (
                    <button
                      key={reportType.id}
                      onClick={() => setSelectedReport(reportType.id)}
                      className={`w-full text-left px-4 py-3 flex items-center space-x-3 hover:bg-gray-50 dark:hover:bg-gray-700 ${
                        selectedReport === reportType.id ? 'bg-indigo-50 dark:bg-indigo-900 border-r-4 border-indigo-500' : ''
                      }`}
                    >
                      <div className={`${reportType.color} rounded-md p-2`}>
                        <Icon className="h-5 w-5 text-white" />
                      </div>
                      <div className="flex-1">
                        <div className="font-medium text-gray-900 dark:text-white">
                          {reportType.name}
                        </div>
                        <div className="text-sm text-gray-500 dark:text-gray-400">
                          {reportType.description}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>

        {/* Report Configuration */}
        <div className="lg:col-span-2">
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                {selectedReportConfig.name} Configuration
              </h3>
            </div>
            <div className="card-body">
              <div className="space-y-6">
                {inputs.length === 0 && (
                  <p className="text-sm text-gray-500 dark:text-gray-400">
                    This report covers all active grants and has no options.
                  </p>
                )}

                {/* Dates */}
                {(inputs.includes('as_of_date') || inputs.includes('start_date')) && (
                  <div>
                    <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
                      Report Period
                    </h4>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {inputs.includes('as_of_date') && dateInput('as_of_date', 'As of Date')}
                      {inputs.includes('start_date') && dateInput('start_date', 'Start Date')}
                      {inputs.includes('end_date') && dateInput('end_date', 'End Date')}
                    </div>
                    {dateRangeInvalid && (
                      <p className="mt-2 text-sm text-red-600">End date must be after start date.</p>
                    )}
                  </div>
                )}

                {/* Filters */}
                {(inputs.includes('project_id') || inputs.includes('budget_id')) && (
                  <div>
                    <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
                      Filters (Optional)
                    </h4>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {inputs.includes('project_id') && (
                        <div>
                          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                            Project
                          </label>
                          <select
                            className="form-select mt-1"
                            value={values.project_id}
                            onChange={setValue('project_id')}
                          >
                            <option value="">All Projects</option>
                            {projects.map(project => (
                              <option key={project.id} value={project.id}>
                                {project.code} - {project.name}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                      {inputs.includes('budget_id') && (
                        <div>
                          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                            Budget
                          </label>
                          <select
                            className="form-select mt-1"
                            value={values.budget_id}
                            onChange={setValue('budget_id')}
                          >
                            <option value="">All Active Budgets</option>
                            {budgets.map(budget => (
                              <option key={budget.id} value={budget.id}>
                                {budget.name} ({budget.budget_year})
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                      {inputs.includes('period') && (
                        <div>
                          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                            Period Type
                          </label>
                          <select
                            className="form-select mt-1"
                            value={values.period}
                            onChange={setValue('period')}
                          >
                            <option value="monthly">Monthly</option>
                            <option value="quarterly">Quarterly</option>
                            <option value="annual">Annual</option>
                          </select>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Action Buttons */}
                <div className="flex items-center justify-between pt-6 border-t border-gray-200 dark:border-gray-700">
                  <div className="text-sm text-gray-500 dark:text-gray-400">
                    Only posted journal entries are included
                  </div>
                  <div className="flex space-x-3">
                    <button
                      onClick={handleGenerateReport}
                      disabled={generateReport.isLoading || dateRangeInvalid || unitScoped}
                      className="btn-primary"
                    >
                      {generateReport.isLoading ? (
                        <>
                          <div className="spinner h-4 w-4 mr-2"></div>
                          Generating...
                        </>
                      ) : (
                        <>
                          <Eye className="h-4 w-4 mr-2" />
                          Generate Report
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Parallel run against the legacy system (Phase 6, docs/parallel-run.md) */}
      <ParallelRunPanel />

      {/* Report Preview Modal */}
      <Modal
        isOpen={showPreview}
        onClose={() => setShowPreview(false)}
        title={`${reportConfig?.name || ''} Preview`}
        size="xl"
      >
        {report && (
          <ReportPreview
            report={report}
            exports={reportConfig?.exports || []}
            exporting={exportReport.isLoading}
            onExport={handleExportReport}
            formatDate={formatDate}
          />
        )}
      </Modal>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Report rendering (shapes from backend/api/reports.py)
// ---------------------------------------------------------------------------
const Th = ({ children, right }) => (
  <th className={`py-2 px-2 ${right ? 'text-right' : 'text-left'}`}>{children}</th>
);
const Td = ({ children, right, className = '' }) => (
  <td className={`py-2 px-2 ${right ? 'text-right' : ''} ${className}`}>{children}</td>
);
const Empty = ({ children = 'No data for the selected options.' }) => (
  <p className="text-center py-6 text-gray-500">{children}</p>
);
const pct = (value) => (typeof value === 'number' ? `${value.toFixed(1)}%` : '-');

const LineItems = ({ title, items, amountKey = 'balance' }) => {
  const formatCurrency = useReportMoney();
  if (!items?.length) return null;
  return (
    <div className="space-y-1">
      <h4 className="font-medium">{title}</h4>
      {items.map(item => (
        <div
          key={item.account_id ?? item.account_name}
          className={`flex justify-between pl-4 ${item.account_code ? '' : 'italic text-gray-600 dark:text-gray-400'}`}
        >
          <span>{item.account_code ? `${item.account_code} - ${item.account_name}` : item.account_name}</span>
          <span className={item[amountKey] < 0 ? 'text-red-600' : ''}>{formatCurrency(item[amountKey] || 0)}</span>
        </div>
      ))}
    </div>
  );
};

const TotalRow = ({ label, amount }) => {
  const formatCurrency = useReportMoney();
  return (
    <div className="border-t pt-2 font-semibold flex justify-between">
      <span>{label}</span>
      <span>{formatCurrency(amount)}</span>
    </div>
  );
};

const TrialBalanceView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const accounts = data.all_accounts || [];
  const summary = data.summary || {};
  if (!accounts.length) return <Empty>No posted balances as of this date.</Empty>;
  return (
    <>
      <table className="w-full">
        <thead>
          <tr className="border-b">
            <Th>Account Code</Th>
            <Th>Account Name</Th>
            <Th>Type</Th>
            <Th right>Debit</Th>
            <Th right>Credit</Th>
          </tr>
        </thead>
        <tbody>
          {accounts.map(item => (
            <tr key={item.account_id} className="border-b">
              <Td>{item.account_code}</Td>
              <Td>{item.account_name}</Td>
              <Td className="capitalize">{item.account_type}</Td>
              <Td right>{item.debit_amount > 0 ? formatCurrency(item.debit_amount) : '-'}</Td>
              <Td right>{item.credit_amount > 0 ? formatCurrency(item.credit_amount) : '-'}</Td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t-2 font-bold">
            <Td>Total</Td>
            <Td />
            <Td />
            <Td right>{formatCurrency(summary.total_debit || 0)}</Td>
            <Td right>{formatCurrency(summary.total_credit || 0)}</Td>
          </tr>
        </tfoot>
      </table>
      <p className={`mt-3 text-sm ${summary.is_balanced ? 'text-green-600' : 'text-red-600'}`}>
        {summary.is_balanced
          ? 'Trial balance is balanced.'
          : `Out of balance by ${formatCurrency(summary.variance || 0)}.`}
      </p>
    </>
  );
};

const BalanceSheetView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const current = data.current_period || {};
  const assets = current.assets || {};
  const liabilities = current.liabilities || {};
  const equity = current.equity || {};
  const summary = data.financial_position_summary || {};
  return (
    <>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
        <div className="space-y-3">
          <h3 className="text-lg font-semibold">ASSETS</h3>
          <LineItems title="Current Assets" items={assets.current_assets} />
          <LineItems title="Non-current Assets" items={assets.non_current_assets} />
          <TotalRow label="Total Assets" amount={assets.total_assets || 0} />
        </div>
        <div className="space-y-3">
          <h3 className="text-lg font-semibold">LIABILITIES & EQUITY</h3>
          <LineItems title="Current Liabilities" items={liabilities.current_liabilities} />
          <LineItems title="Non-current Liabilities" items={liabilities.non_current_liabilities} />
          <TotalRow label="Total Liabilities" amount={liabilities.total_liabilities || 0} />
          <LineItems title="Equity" items={equity.equity_items} />
          <TotalRow label="Total Equity" amount={equity.total_equity || 0} />
          <TotalRow
            label="Total Liabilities & Equity"
            amount={(liabilities.total_liabilities || 0) + (equity.total_equity || 0)}
          />
        </div>
      </div>
      <p className="mt-3 text-xs text-gray-500">
        Balances are signed: contra accounts and overdrawn balances show as negative amounts.
      </p>
      {summary.balance_check === false && (
        <div className="mt-3 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300">
          <p className="font-semibold">The balance sheet does not balance.</p>
          <p>
            Total assets differ from total liabilities plus net assets by{' '}
            {formatCurrency(summary.difference || 0)}. Check for unposted or one-sided entries and review the trial balance.
          </p>
        </div>
      )}
    </>
  );
};

const IncomeStatementView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const current = data.current_period || {};
  const revenues = current.revenues || {};
  const expenses = current.expenses || {};
  const ratios = data.financial_ratios || {};
  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <h3 className="text-lg font-semibold">REVENUE</h3>
        <LineItems title="By account" items={revenues.by_account} amountKey="amount" />
        <TotalRow label="Total Revenue" amount={revenues.total_revenue || 0} />
      </div>
      <div className="space-y-3">
        <h3 className="text-lg font-semibold">EXPENSES</h3>
        <LineItems title="By account" items={expenses.by_account} amountKey="amount" />
        <div className="pl-4 text-sm text-gray-600 space-y-1">
          <div className="flex justify-between"><span>Program services</span><span>{formatCurrency(expenses.by_function?.program_services || 0)}</span></div>
          <div className="flex justify-between"><span>Management & general</span><span>{formatCurrency(expenses.by_function?.management_general || 0)}</span></div>
          <div className="flex justify-between"><span>Fundraising</span><span>{formatCurrency(expenses.by_function?.fundraising || 0)}</span></div>
        </div>
        <TotalRow label="Total Expenses" amount={expenses.total_expenses || 0} />
      </div>
      <TotalRow label="Change in Net Assets" amount={current.net_income || 0} />
      <div className="grid grid-cols-3 gap-4 text-sm text-center">
        <div><div className="font-semibold">{pct(ratios.program_expense_ratio)}</div><div className="text-gray-500">Program ratio</div></div>
        <div><div className="font-semibold">{pct(ratios.admin_ratio)}</div><div className="text-gray-500">Admin ratio</div></div>
        <div><div className="font-semibold">{pct(ratios.fundraising_ratio)}</div><div className="text-gray-500">Fundraising ratio</div></div>
      </div>
    </div>
  );
};

const CashFlowView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const { formatDate } = useLanguage();
  const summary = data.cash_flow_summary || {};
  const section = (title, rows, total) => (
    <div className="space-y-1">
      <h4 className="font-medium">{title}</h4>
      {rows?.length ? rows.map((row, index) => (
        <div key={index} className="flex justify-between pl-4 text-sm">
          <span>{formatDate(row.date)} - {row.description}</span>
          <span>{formatCurrency(row.amount)}</span>
        </div>
      )) : <p className="pl-4 text-sm text-gray-500">No movements</p>}
      <TotalRow label={`Net cash from ${title.toLowerCase()}`} amount={total || 0} />
    </div>
  );
  return (
    <div className="space-y-6">
      <div className="flex justify-between"><span>Opening cash balance</span><span>{formatCurrency(summary.opening_cash_balance || 0)}</span></div>
      {section('Operating Activities', data.operating_activities, summary.cash_from_operating)}
      {section('Investing Activities', data.investing_activities, summary.cash_from_investing)}
      {section('Financing Activities', data.financing_activities, summary.cash_from_financing)}
      <TotalRow label="Net change in cash" amount={summary.net_change_in_cash || 0} />
      <TotalRow label="Closing cash balance" amount={summary.closing_cash_balance || 0} />
      {Math.abs(summary.reconciliation_difference || 0) >= 0.01 && (
        <p className="text-sm text-red-600">
          Reconciliation difference: {formatCurrency(summary.reconciliation_difference)}
        </p>
      )}
    </div>
  );
};

const GrantUtilizationView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const grants = data.grants || [];
  const summary = data.summary || {};
  if (!grants.length) return <Empty>No active grants.</Empty>;
  return (
    <>
      <table className="w-full">
        <thead>
          <tr className="border-b">
            <Th>Grant</Th>
            <Th>Donor</Th>
            <Th>Project</Th>
            <Th right>Amount</Th>
            <Th right>Utilized</Th>
            <Th right>Utilization</Th>
            <Th right>Days Left</Th>
          </tr>
        </thead>
        <tbody>
          {grants.map(grant => (
            <tr key={grant.grant_id} className="border-b">
              <Td>{grant.grant_number} - {grant.title}</Td>
              <Td>{grant.donor?.name}</Td>
              <Td>{grant.project?.name || '-'}</Td>
              <Td right>{formatCurrency(grant.financial?.grant_amount || 0)}</Td>
              <Td right>{formatCurrency(grant.financial?.utilized_amount || 0)}</Td>
              <Td right className={grant.performance_status === 'over_budget' ? 'text-red-600' : ''}>
                {pct(grant.financial?.utilization_percentage)}
              </Td>
              <Td right>{grant.timeline?.days_remaining}</Td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-4 grid grid-cols-3 gap-4 text-sm text-center">
        <div><div className="font-semibold">{formatCurrency(summary.total_grant_amount || 0)}</div><div className="text-gray-500">Total granted</div></div>
        <div><div className="font-semibold">{formatCurrency(summary.total_utilized_amount || 0)}</div><div className="text-gray-500">Utilized</div></div>
        <div><div className="font-semibold">{pct(summary.overall_utilization_rate)}</div><div className="text-gray-500">Overall utilization</div></div>
      </div>
    </>
  );
};

const ProjectSummaryView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const projects = data.projects || [];
  if (!projects.length) return <Empty>No active projects.</Empty>;
  return (
    <table className="w-full">
      <thead>
        <tr className="border-b">
          <Th>Project</Th>
          <Th>Cost Center</Th>
          <Th right>Budget</Th>
          <Th right>Expenses</Th>
          <Th right>Variance</Th>
          <Th right>Utilization</Th>
          <Th right>Grant Funding</Th>
        </tr>
      </thead>
      <tbody>
        {projects.map(({ project, financial = {}, performance = {} }) => (
          <tr key={project.id} className="border-b">
            <Td>{project.code} - {project.name}</Td>
            <Td>{project.cost_center || '-'}</Td>
            <Td right>{formatCurrency(financial.budget_amount || 0)}</Td>
            <Td right>{formatCurrency(financial.total_expenses || 0)}</Td>
            <Td right className={performance.status === 'over_budget' ? 'text-red-600' : ''}>
              {formatCurrency(financial.budget_variance || 0)}
            </Td>
            <Td right>{pct(financial.budget_utilization_percentage)}</Td>
            <Td right>{formatCurrency(financial.total_grant_funding || 0)}</Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
};

const BudgetComparisonView = ({ data }) => {
  const formatCurrency = useReportMoney();
  const comparisons = data.comparisons || [];
  if (!comparisons.length) return <Empty>No active budgets.</Empty>;
  return (
    <div className="space-y-8">
      {comparisons.map(({ budget, line_comparisons = [], summary = {} }) => (
        <div key={budget.id}>
          <h3 className="font-semibold">
            {budget.name} ({budget.budget_year}){budget.project_name ? ` - ${budget.project_name}` : ''}
          </h3>
          <p className="text-sm text-gray-500 mb-2">{budget.period}</p>
          {line_comparisons.length ? (
            <table className="w-full">
              <thead>
                <tr className="border-b">
                  <Th>Account</Th>
                  <Th right>Budgeted</Th>
                  <Th right>Actual</Th>
                  <Th right>Variance</Th>
                  <Th right>Variance %</Th>
                </tr>
              </thead>
              <tbody>
                {line_comparisons.map((line, index) => (
                  <tr key={`${line.account?.id}-${line.period_month ?? index}`} className="border-b">
                    <Td>
                      {line.account?.code} - {line.account?.name}
                      {line.period_month ? ` (month ${line.period_month})` : ''}
                    </Td>
                    <Td right>{formatCurrency(line.budgeted_amount)}</Td>
                    <Td right>{formatCurrency(line.actual_amount)}</Td>
                    <Td right className={line.variance_type === 'unfavorable' ? 'text-red-600' : 'text-green-600'}>
                      {formatCurrency(line.variance)}
                    </Td>
                    <Td right>{pct(line.variance_percentage)}</Td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t-2 font-bold">
                  <Td>Total</Td>
                  <Td right>{formatCurrency(summary.total_budgeted || 0)}</Td>
                  <Td right>{formatCurrency(summary.total_actual || 0)}</Td>
                  <Td right>{formatCurrency(summary.total_variance || 0)}</Td>
                  <Td right>{pct(summary.variance_percentage)}</Td>
                </tr>
              </tfoot>
            </table>
          ) : (
            <Empty>This budget has no lines.</Empty>
          )}
        </div>
      ))}
    </div>
  );
};

const REPORT_VIEWS = {
  'trial-balance': TrialBalanceView,
  'balance-sheet': BalanceSheetView,
  'income-statement': IncomeStatementView,
  'cash-flow': CashFlowView,
  'grant-utilization': GrantUtilizationView,
  'project-financial-summary': ProjectSummaryView,
  'budget-comparison': BudgetComparisonView,
};

// Report Preview Component
const ReportPreview = ({ report, exports, exporting, onExport, formatDate }) => {
  const { data, params, type } = report;
  const View = REPORT_VIEWS[type];
  const info = data.report_info || {};

  let period = info.period || '';
  if (params.as_of_date) period = `As of ${formatDate(params.as_of_date)}`;
  else if (params.start_date && params.end_date) {
    period = `${formatDate(params.start_date)} to ${formatDate(params.end_date)}`;
  }

  return (
    <div className="space-y-6">
      {/* Report Content */}
      <div className="bg-white dark:bg-gray-800 p-6 border rounded-lg max-h-[60vh] overflow-auto">
        <div className="text-center border-b pb-4 mb-4">
          <h2 className="text-xl font-bold">{info.report_name}</h2>
          {period && <p className="text-gray-600 dark:text-gray-400">{period}</p>}
          {info.currency && <p className="text-xs text-gray-500">Currency: {info.currency}</p>}
        </div>
        <ReportCurrencyContext.Provider value={info.currency || undefined}>
          {View ? <View data={data} /> : <Empty />}
        </ReportCurrencyContext.Provider>
      </div>

      {/* Export Options */}
      {exports.length > 0 && (
        <div className="flex items-center justify-between pt-4 border-t">
          <div className="text-sm text-gray-500">
            Download this report:
          </div>
          <div className="flex space-x-2">
            {exports.map(option => (
              <button
                key={`${option.kind}-${option.format}`}
                onClick={() => onExport(option)}
                disabled={exporting}
                className="btn-secondary"
              >
                {option.format === 'excel' ? (
                  <FileSpreadsheet className="h-4 w-4 mr-2" />
                ) : option.format === 'csv' ? (
                  <FileText className="h-4 w-4 mr-2" />
                ) : (
                  <Download className="h-4 w-4 mr-2" />
                )}
                {option.label}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

export default Reports;
