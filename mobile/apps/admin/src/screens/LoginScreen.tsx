import React from 'react';

import { LoginForm } from '@mizan/core';

import { ADMIN } from '../theme';

export default function LoginScreen() {
  return (
    <LoginForm
      logo={require('../../assets/mark.png')}
      title="Espace Direction"
      subtitle="Pilotage, facturation et supervision"
      brandColor={ADMIN.primary}
      buttonColor={ADMIN.primary}
    />
  );
}
