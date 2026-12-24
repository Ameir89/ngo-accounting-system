// frontend/src/components/Forms/SupplierForm.jsx

import { Save, X } from 'lucide-react';
import { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';

const EMAIL_PATTERN = /^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/;
const PHONE_PATTERN = /^\+?[0-9]{4,16}$/;

// Flattens a supplier as returned by GET /suppliers (contact_info,
// business_info nested) into the flat shape POST/PUT /suppliers accept.
const toFormValues = (supplier) => ({
  name: supplier?.name || '',
  name_ar: supplier?.name_ar || '',
  contact_person: supplier?.contact_info?.contact_person || '',
  email: supplier?.contact_info?.email || '',
  phone: supplier?.contact_info?.phone || '',
  address: supplier?.contact_info?.address || '',
  tax_number: supplier?.business_info?.tax_number || '',
  payment_terms: supplier?.business_info?.payment_terms || '30 days',
  is_active: supplier ? !!supplier.is_active : true
});

const SupplierForm = ({
  onSubmit,
  onCancel,
  loading = false,
  editData = null
}) => {
  const { t } = useLanguage();
  const isEdit = !!editData;
  const [values, setValues] = useState(() => toFormValues(editData));
  const [errors, setErrors] = useState({});

  const paymentTermsOptions = [
    { value: 'cash', label: t('Cash on Delivery') },
    { value: '15 days', label: t('15 Days') },
    { value: '30 days', label: t('30 Days') },
    { value: '45 days', label: t('45 Days') },
    { value: '60 days', label: t('60 Days') },
    { value: '90 days', label: t('90 Days') }
  ];
  // Keep a stored value that isn't one of the presets selectable
  if (values.payment_terms && !paymentTermsOptions.some((o) => o.value === values.payment_terms)) {
    paymentTermsOptions.push({ value: values.payment_terms, label: values.payment_terms });
  }

  const setField = (name, value) => {
    setValues((prev) => ({ ...prev, [name]: value }));
    if (errors[name]) setErrors((prev) => ({ ...prev, [name]: null }));
  };

  const validate = () => {
    const next = {};
    if (!values.name.trim()) next.name = 'This field is required';
    else if (values.name.length > 200) next.name = 'Must be no more than 200 characters';
    if (!values.email.trim()) next.email = 'This field is required';
    else if (!EMAIL_PATTERN.test(values.email.trim())) next.email = 'Please enter a valid email address';
    if (values.phone && !PHONE_PATTERN.test(values.phone.replace(/[\s\-()]/g, ''))) {
      next.phone = 'Please enter a valid phone number';
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validate()) return;
    const payload = {
      name: values.name.trim(),
      name_ar: values.name_ar.trim() || null,
      contact_person: values.contact_person.trim() || null,
      email: values.email.trim(),
      phone: values.phone.trim() || null,
      address: values.address.trim() || null,
      tax_number: values.tax_number.trim() || null,
      payment_terms: values.payment_terms
    };
    if (isEdit) payload.is_active = values.is_active;
    onSubmit(payload);
  };

  const labelClass = 'block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1';
  const inputClass = (name, base = 'form-input') => `${base} ${errors[name] ? 'border-red-500' : ''}`;
  const fieldError = (name) =>
    errors[name] ? <p className="mt-1 text-sm text-red-600">{errors[name]}</p> : null;

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {/* Basic Information */}
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
          {t('Basic Information')}
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className={labelClass}>
              {t('Supplier Name')} <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              className={inputClass('name')}
              value={values.name}
              onChange={(e) => setField('name', e.target.value)}
              placeholder="Enter supplier name"
            />
            {fieldError('name')}
          </div>

          <div>
            <label className={labelClass}>{t('Supplier Name (Arabic)')}</label>
            <input
              type="text"
              className="form-input"
              dir="rtl"
              value={values.name_ar}
              onChange={(e) => setField('name_ar', e.target.value)}
              placeholder="اسم المورد"
            />
          </div>

          <div>
            <label className={labelClass}>{t('Contact Person')}</label>
            <input
              type="text"
              className="form-input"
              value={values.contact_person}
              onChange={(e) => setField('contact_person', e.target.value)}
              placeholder="Contact person name"
            />
          </div>

          <div>
            <label className={labelClass}>
              {t('Email Address')} <span className="text-red-500">*</span>
            </label>
            <input
              type="email"
              className={inputClass('email')}
              value={values.email}
              onChange={(e) => setField('email', e.target.value)}
              placeholder="supplier@example.com"
            />
            {fieldError('email')}
          </div>

          <div>
            <label className={labelClass}>{t('Phone Number')}</label>
            <input
              type="tel"
              className={inputClass('phone')}
              value={values.phone}
              onChange={(e) => setField('phone', e.target.value)}
              placeholder="+1-234-567-8900"
            />
            {fieldError('phone')}
          </div>

          <div>
            <label className={labelClass}>{t('Tax Number')}</label>
            <input
              type="text"
              className="form-input"
              value={values.tax_number}
              onChange={(e) => setField('tax_number', e.target.value)}
              placeholder="TAX123456789"
            />
          </div>
        </div>
      </div>

      {/* Address Information */}
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
          {t('Address Information')}
        </h3>
        <label className={labelClass}>{t('Address')}</label>
        <textarea
          className="form-textarea"
          rows={3}
          value={values.address}
          onChange={(e) => setField('address', e.target.value)}
          placeholder="Enter full address"
        />
      </div>

      {/* Payment Information */}
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
          {t('Payment Information')}
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className={labelClass}>{t('Payment Terms')}</label>
            <select
              className="form-select"
              value={values.payment_terms}
              onChange={(e) => setField('payment_terms', e.target.value)}
            >
              {paymentTermsOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          {isEdit && (
            <div className="flex items-end">
              <label className="inline-flex items-center text-sm text-gray-700 dark:text-gray-300">
                <input
                  type="checkbox"
                  className="form-checkbox mr-2"
                  checked={values.is_active}
                  onChange={(e) => setField('is_active', e.target.checked)}
                />
                {t('active')}
              </label>
            </div>
          )}
        </div>
      </div>

      {/* Form Actions */}
      <div className="flex items-center justify-end space-x-3 pt-6 border-t border-gray-200 dark:border-gray-700">
        <button
          type="button"
          onClick={onCancel}
          disabled={loading}
          className="btn-secondary"
        >
          <X className="h-4 w-4 mr-2" />
          {t('cancel')}
        </button>

        <button
          type="submit"
          disabled={loading}
          className="btn-primary"
        >
          <Save className="h-4 w-4 mr-2" />
          {loading ? t('saving...') : t('save')}
        </button>
      </div>
    </form>
  );
};

export default SupplierForm;
