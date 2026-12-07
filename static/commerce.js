(() => {
  const get = id => document.getElementById(id);
  const checkout = get('commerce-order');
  const checkoutDialog = get('commerce-checkout-dialog');
  const trialDialog = get('commerce-trial-dialog');
  const trialOffer = get('commerce-trial-offer');
  const sms = get('commerce-sms');
  const verify = get('commerce-verify');
  const history = get('commerce-history');
  const status = get('commerce-payment-status');
  const smsStatus = get('commerce-sms-status');
  let checkoutId;
  let pendingRequest;
  let challenge;
  let founderCheckout = false;

  async function api(path, payload) {
    const options = payload === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
    };
    const response = await fetch('/api/' + path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Cererea a eșuat.');
    return data;
  }

  function withButton(form, callback, message) {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const button = form.querySelector('button');
      button.disabled = true;
      try { await callback(Object.fromEntries(new FormData(form)), button); }
      catch (error) { message.textContent = error.message; }
      finally { if (!button.dataset.cooldown && (form !== checkout || !checkoutId)) button.disabled = false; }
    });
  }

  const labels = {PENDING:'Pregătim comanda', CREATING:'Pregătim comanda',
    AWAITING_CONFIRMATION:'Verificăm confirmarea plății', PAID:'Plătită',
    FAILED:'Plată eșuată', CANCELLED:'Anulată', EXPIRED:'Expirată', REFUNDED:'Rambursată',
    REVIEW:'Comanda este în verificare'};
  async function refresh() {
    const {orders} = await api('commerce/orders');
    history.replaceChildren(...orders.map(order => {
      const item = document.createElement('li');
      const product = order.product_code === 'FOUNDER' ? 'Founder Pack · ' : '';
      item.textContent = product + order.hours + ' ore · ' + order.amount / 100 + ' lei · ' + labels[order.state];
      if (order.invoice_state === 'ISSUED' || (order.checkout_url && order.state === 'AWAITING_CONFIRMATION')) {
        const link = document.createElement('a');
        link.className = 'button button-quiet';
        link.href = order.invoice_state === 'ISSUED' ?
          '/api/commerce/orders/' + order.id + '/invoice' : order.checkout_url;
        if (order.invoice_state === 'ISSUED') {
          link.textContent = 'Deschide factura';
          link.target = '_blank';
          link.rel = 'noopener';
        } else {
          link.textContent = 'Continuă plata';
        }
        item.append(link);
      }
      if (order.id === checkoutId) {
        status.textContent = labels[order.state];
        if (order.checkout_url && order.state === 'AWAITING_CONFIRMATION' && checkoutDialog.open) {
          checkoutId = undefined;
          window.location.assign(order.checkout_url);
        } else if (['PAID','FAILED','CANCELLED','REVIEW'].includes(order.state)) {
          checkoutId = undefined;
          checkout.querySelector('button').disabled = false;
        }
      }
      return item;
    }));
  }

  if (checkout) {
    for (const button of document.querySelectorAll('[data-buy-package]')) {
      button.addEventListener('click', () => {
        if (!checkoutId) {
          founderCheckout = false;
          checkout.elements.hours.value = button.dataset.buyPackage;
          get('commerce-selected-package').textContent = button.dataset.packageLabel;
          status.textContent = '';
        }
        checkoutDialog.showModal();
      });
    }
    const founderButton = document.querySelector('[data-buy-founder]');
    founderButton?.addEventListener('click', () => {
      if (!checkoutId) {
        founderCheckout = true;
        checkout.elements.hours.value = 10;
        get('commerce-selected-package').textContent = 'Founder Pack · 10 ore · 29 lei';
        status.textContent = '';
      }
      checkoutDialog.showModal();
    });
    const setCompany = () => {
      const company = checkout.elements.type.value === 'company';
      get('commerce-vat-field').hidden = !company;
      checkout.elements.vat_code.disabled = !company;
      checkout.elements.vat_code.required = company;
    };
    checkout.elements.type.addEventListener('change', setCompany);
    setCompany();
    withButton(checkout, async form => {
      const {hours, ...billing} = form;
      const payload = {hours:Number(hours), billing, ...(founderCheckout ? {product:'FOUNDER'} : {})};
      const signature = JSON.stringify(payload);
      if (pendingRequest?.signature !== signature) pendingRequest = {signature, id:crypto.randomUUID()};
      const order = await api('commerce/orders', {...payload, request_id:pendingRequest.id});
      pendingRequest = undefined;
      checkoutId = order.id;
      founderCheckout = false;
      status.textContent = labels[order.state];
      await refresh();
    }, status);
    const poll = () => refresh().catch(error => {
      (checkoutDialog.open ? status : get('commerce-history-status')).textContent = error.message;
    });
    setTimeout(poll, 1500);
    setInterval(() => { if (location.hash === '#ore') poll(); }, 3500);
  }

  if (sms && verify) {
    const trialResult = get('commerce-trial-result');
    api('commerce/catalog').then(data => { trialOffer.hidden = !data.trial_available; })
      .catch(error => { trialResult.textContent = error.message; });
    get('commerce-trial-open').addEventListener('click', () => {
      trialDialog.showModal();
      if (challenge) verify.elements.code.focus();
    });
    withButton(sms, async ({phone}, button) => {
      const receipt = await api('commerce/otp/send', {phone});
      challenge = receipt.challenge;
      verify.hidden = false;
      verify.elements.code.focus();
      verify.reset();
      smsStatus.textContent = 'Introdu codul primit prin SMS.';
      sms.elements.phone.readOnly = true;
      button.textContent = 'Retrimite codul';
      button.dataset.cooldown = '1';
      setTimeout(() => {
        delete button.dataset.cooldown;
        button.disabled = false;
      }, receipt.retry_after * 1000);
    }, smsStatus);
    withButton(verify, async ({code}) => {
      const result = await api('commerce/otp/verify', {code,challenge});
      if (result.awarded) {
        trialOffer.hidden = true;
        trialResult.textContent = 'Ora gratuită a fost activată.';
        trialDialog.close();
        window.dispatchEvent(new Event('commerce-balance-changed'));
      } else {
        smsStatus.textContent = 'Telefon verificat. Ora gratuită a fost deja folosită pentru acest cont sau număr.';
      }
      challenge = undefined;
      verify.reset();
      verify.hidden = true;
      sms.elements.phone.readOnly = false;
      sms.querySelector('button').textContent = 'Trimite cod prin SMS';
      if (!result.awarded) {
        const state = await api('commerce/catalog');
        trialOffer.hidden = !state.trial_available;
      }
    }, smsStatus);
  }

  const admin = get('commerce-admin');
  if (admin) {
    const names = {paid:'Plăți confirmate', pending:'Comenzi în așteptare', order_issues:'Comenzi cu probleme',
      invoices_pending:'Facturi în așteptare', invoices_review:'Facturi de verificat',
      invoice_email_sent:'Emailuri factură trimise', invoice_email_review:'Emailuri de verificat',
      events_processed:'Evenimente procesate', sms_accepted:'SMS-uri acceptate', verified_phones:'Telefoane verificate',
      duplicate_events:'Evenimente duplicate', trials:'Trialuri acordate', otp_locked:'Coduri blocate'};
    const refreshAdmin = () => {
      if (location.hash !== '#administrare') return;
      api('admin/commerce').then(data => {
        admin.replaceChildren(...Object.entries(names).map(([key,label]) => {
          const item = document.createElement('li');
          item.textContent = label + ' · ' + data[key];
          return item;
        }));
      }).catch(error => { admin.textContent = error.message; });
      const spv = get('commerce-spv');
      api('admin/commerce/spv').then(({invoices}) => {
        spv.replaceChildren(...invoices.map(invoice => {
          const row = document.createElement('li');
          row.textContent = invoice.series + ' ' + invoice.number + ' · '
            + new Date(invoice.issued_at).toLocaleDateString('ro-RO') + ' · ' + invoice.amount / 100 + ' lei';
          return row;
        }));
      }).catch(error => { spv.textContent = error.message; });
    };
    window.addEventListener('hashchange', refreshAdmin);
    refreshAdmin();
  }
})();
