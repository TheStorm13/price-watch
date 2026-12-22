() => {
    if (location.origin !== 'https://www.wildberries.ru') return false;
    if (!window.wb?.spa) {
        const prompt = /подтвердите, что вы человек|пройдите проверку|введите код с картинки/i;
        return prompt.test(document.body?.innerText ?? '') ? 'challenge' : false;
    }
    // Read only modules already initialized by the storefront. Their numeric IDs
    // change between deployments, so resolve the services by named exports.
    let cache;
    window.rspackChunkwebsite?.push([[crypto.randomUUID()], {}, loader => { cache = loader.c; }]);
    if (!cache) return 'unsupported';
    const modules = Object.values(cache).map(module => module.exports).filter(Boolean);
    const container = modules.find(api => typeof api.Container?.get === 'function')?.Container;
    const tokens = modules.find(api => api.UserHelperToken && api.XnmToken);
    if (!container || !tokens) return 'unsupported';
    let user, xnm;
    try {
        const services = container.get();
        user = services.get(tokens.UserHelperToken);
        xnm = services.get(tokens.XnmToken);
    } catch {
        return 'unsupported';
    }
    if (![user?.getXinfo, user?.getCurrency, user?.getUserGrade, user?.setDiscountForUnAuth,
          xnm?.getXnmProducts].every(method => typeof method === 'function')) return 'unsupported';
    const url = modules.find(api => typeof api.urlProductStatic === 'function');
    const images = modules.find(api => typeof api.getCardImgName === 'function');
    window.__priceWatchWbServices = {user, xnm, helpers: {url, getCardImgName: images?.getCardImgName}};
    return 'ready';
}
