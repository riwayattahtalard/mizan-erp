import React from 'react';

import { COLORS, LoginForm } from '@mizan/core';

export default function LoginScreen() {
  return (
    <LoginForm
      logo={require('../../assets/mark.png')}
      title="Espace Terrain"
      subtitle="Connectez-vous pour voir votre planning"
      brandColor={COLORS.primaryDark}
      buttonColor={COLORS.primary}
    />
  );
}
