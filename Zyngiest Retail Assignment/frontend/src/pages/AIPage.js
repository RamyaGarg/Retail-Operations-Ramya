import React, { useState, useEffect } from 'react';
import { aiApi } from '../api/client';
import { FiUpload, FiFileText, FiCheckCircle, FiRefreshCw, FiX } from 'react-icons/fi';

export default function AIPage() {
  const [invoices, setInvoices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploadStatus, setUploadStatus] = useState(null);
  const [selectedExtraction, setSelectedExtraction] = useState(null);
  const [showModal, setShowModal] = useState(false);

  useEffect(() => {
    loadExtractions();
  }, []);

  const loadExtractions = async () => {
    setLoading(true);
    try {
      const res = await aiApi.getExtractions();
      // Map results to invoices format for display
      const invoiceList = res.data.results.map(r => ({
        id: r.filename.replace('EXTRACTED_', ''),
        source: r.filename,
        size: r.size,
        status: 'ready',
      }));
      setInvoices(invoiceList);
    } catch (err) {
      console.error('Failed to load extractions:', err);
      setInvoices([]);
    } finally {
      setLoading(false);
    }
  };

  const handleFileUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    setUploadStatus({ type: 'info', message: `Processing ${file.name} with AI...` });

    try {
      const res = await aiApi.extractInvoice(file);
      setUploadStatus({
        type: 'success',
        message: `Extraction complete: ${res.lines_extracted} lines found, ${res.lines_matched} matched to price list.`,
      });
      loadExtractions();
    } catch (err) {
      setUploadStatus({
        type: 'danger',
        message: `Processing failed: ${err.response?.data?.detail || err.message}`,
      });
    }
  };

  const handleViewDetails = async (source) => {
    try {
      const res = await aiApi.getExtraction(source);
      setSelectedExtraction(res.data);
      setShowModal(true);
    } catch (err) {
      alert('Failed to load extraction details: ' + err.message);
    }
  };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '24px' }}>
        <h2 style={{ fontSize: '24px', fontWeight: 600 }}>AI Invoice Processing</h2>
      </div>

      {/* Upload Zone */}
      <div className="card" style={{ marginBottom: '24px' }}>
        <div className="card-header">
          <h3 className="card-title">Upload Invoice for AI Extraction</h3>
        </div>
        <div className="card-body">
          <div style={{
            border: '2px dashed var(--border)',
            borderRadius: 'var(--radius)',
            padding: '40px',
            textAlign: 'center',
            background: 'var(--background)',
          }}>
            <FiUpload size={36} style={{ color: 'var(--primary)', marginBottom: '12px' }} />
            <h3 style={{ marginBottom: '8px' }}>Drag & Drop or Click to Upload</h3>
            <p style={{ color: 'var(--text-secondary)', marginBottom: '16px' }}>
              Supports: PDF, PNG, JPG
            </p>
            <label className="btn btn-primary">
              Select File
              <input type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={handleFileUpload} style={{ display: 'none' }} />
            </label>

            {uploadStatus && (
              <div className={`badge badge-${uploadStatus.type}`} style={{ marginTop: '16px', fontSize: '13px' }}>
                {uploadStatus.message}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Extractions List */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Extracted Invoices</h2>
        </div>
        <div className="card-body" style={{ padding: 0 }}>
          {loading ? (
            <div className="loading" style={{ padding: '40px' }}><div className="spinner"></div></div>
          ) : invoices.length === 0 ? (
            <div style={{ padding: '40px', textAlign: 'center', color: 'var(--text-secondary)' }}>
              No extractions yet. Upload an invoice to get started.
            </div>
          ) : (
            <div className="table-container">
              <table>
                <thead>
                  <tr>
                    <th>Invoice File</th>
                    <th>Status</th>
                    <th>Size</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {invoices.map(inv => (
                    <tr key={inv.source}>
                      <td style={{ fontFamily: 'monospace', fontSize: '13px' }}>{inv.id}</td>
                      <td>
                        <span className="badge badge-success">Ready</span>
                      </td>
                      <td>{Math.round(inv.size / 1024)} KB</td>
                      <td>
                        <button className="btn btn-secondary btn-sm" onClick={() => handleViewDetails(inv.source)}>
                          <FiFileText size={14} /> View
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Extraction Detail Modal */}
      {showModal && selectedExtraction && (
        <div className="modal-overlay">
          <div className="modal" style={{ maxWidth: '800px' }}>
            <div className="modal-header">
              <h3 className="modal-title">Extraction: {selectedExtraction.filename}</h3>
              <button className="modal-close" onClick={() => setShowModal(false)}><FiX size={18} /></button>
            </div>
            <div className="modal-body">
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '16px', marginBottom: '24px' }}>
                <div>
                  <div style={{ fontSize: '12px', color: 'var(--text-secondary)', textTransform: 'uppercase' }}>Lines Extracted</div>
                  <div style={{ fontWeight: 600, fontSize: '24px' }}>{selectedExtraction.lines_extracted}</div>
                </div>
                <div>
                  <div style={{ fontSize: '12px', color: 'var(--text-secondary)', textTransform: 'uppercase' }}>Lines Matched</div>
                  <div style={{ fontWeight: 600, fontSize: '24px' }}>{selectedExtraction.lines_matched}</div>
                </div>
              </div>

              {/* Line Items Table */}
              {selectedExtraction.lines && selectedExtraction.lines.length > 0 && (
                <>
                  <h4 style={{ marginBottom: '12px' }}>Line Items</h4>
                  <div className="table-container">
                    <table>
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>Description</th>
                          <th>Item Code</th>
                          <th>Qty</th>
                          <th>Unit Price</th>
                          <th>Line Total</th>
                          <th>Matches</th>
                          <th>Confidence</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selectedExtraction.lines.map(item => (
                          <tr key={item.line_number}>
                            <td>{item.line_number}</td>
                            <td>{item.description}</td>
                            <td style={{ fontFamily: 'monospace' }}>{item.item_code || '-'}</td>
                            <td>{item.quantity}</td>
                            <td>£{formatCurrency(item.unit_price)}</td>
                            <td style={{ fontWeight: 600 }}>£{formatCurrency(item.line_total)}</td>
                            <td>{item.item_code ? 'Yes' : 'No'}</td>
                            <td>{(item.confidence * 100).toFixed(1)}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}

              {/* Subtotal Validation */}
              {selectedExtraction.computed_subtotal && (
                <div style={{ marginTop: '24px', padding: '16px', background: 'var(--background)', borderRadius: 'var(--radius)' }}>
                  <h4 style={{ marginBottom: '8px' }}>Subtotal Validation</h4>
                  <div>Computed: £{formatCurrency(selectedExtraction.computed_subtotal)}</div>
                  {selectedExtraction.subtotal_matches_invoice !== null && (
                    <div style={{ color: selectedExtraction.subtotal_matches_invoice ? 'var(--success)' : 'var(--danger)' }}>
                      {selectedExtraction.subtotal_matches_invoice ? '✓ Invoice subtotal matches computed subtotal' : '✗ Discrepancy detected'}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="modal-footer">
              <button className="btn btn-secondary" onClick={() => setShowModal(false)}>Close</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function formatCurrency(val) {
  return parseFloat(val).toFixed(2);
}